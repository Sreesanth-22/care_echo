import asyncio
import json
import logging
import uuid
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from services.transcript_service import save_transcript
from database import get_db
from services.session_service import get_session
from services.cleanup_service import clean_transcript
from services import audio_archive, llm_service
from services.asr import ASRSessionConfig, get_realtime_asr

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ws")


async def _connect_with_retries(asr_session, websocket, conn, attempts=10, delay=2.0):
    """Connect the active RealtimeASRSession, retrying transient handshake failures."""
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            await asr_session.connect()
            if attempt > 1:
                try:
                    await websocket.send_json({"type": "connected"})
                except Exception:
                    pass
            return
        except Exception as e:
            last_error = e
            if attempt == attempts:
                raise
            logger.warning(f"[{conn}] ASR connect attempt {attempt} failed: {e}. Retrying in {delay}s")
            try:
                await websocket.send_json({
                    "type": "reconnecting",
                    "attempt": attempt,
                    "of": attempts,
                })
            except Exception:
                pass
            await asyncio.sleep(delay)
    raise last_error


@router.websocket("/stream/{session_id}")
async def audio_stream(websocket: WebSocket, session_id: str):
    await websocket.accept()
    conn = uuid.uuid4().hex[:6]

    raw_type = websocket.query_params.get("type", "senior_doctor").lower()
    provider_name = websocket.query_params.get("asr_provider")
    if "nurse" in raw_type:
        role = "nurse"
        suffix = "nurse"
    elif "junior" in raw_type or "jr" in raw_type:
        role = "junior_doctor"
        suffix = "junior"
    else:
        role = "senior_doctor"
        suffix = "senior"

    logger.info(f"[{conn}] WebSocket accepted for session {session_id} (role={role})")

    db = next(get_db())
    session = get_session(db, session_id)
    if not session:
        db.close()
        logger.warning(f"[{conn}] Session not found: {session_id}")
        await websocket.close(code=4004, reason="Session not found")
        return

    # A new recording session overwrites the previous recording for this role
    if role == "senior_doctor" and session.status == "transcribed":
        session.status = "started"
        db.commit()
        db.refresh(session)
    db.close()

    provider = get_realtime_asr(provider_name)
    asr_session = provider.create_session(ASRSessionConfig(department=session.department))

    # Recording is best-effort: raw PCM is stored temporarily and only finalized
    # if valid transcription lines are produced.
    audio_path, audio_file = None, None
    try:
        audio_path, audio_file = audio_archive.open_recording(session_id, suffix=suffix)
    except Exception as e:
        logger.error(f"[{conn}] could not open audio archive: {e}")

    transcript_lines = []
    audio_bytes_count = 0
    ws_open = True

    async def notify_error(message: str):
        if ws_open:
            try:
                await websocket.send_json({
                    "type": "error",
                    "message": message,
                })
            except Exception:
                pass

    try:
        await _connect_with_retries(asr_session, websocket, conn)
        logger.info(f"ASR session ({provider.name}) started for {role}")

        async def send_audio():
            nonlocal ws_open, audio_bytes_count
            try:
                while True:
                    msg = await websocket.receive()

                    if msg.get("type") == "websocket.disconnect":
                        logger.info("Browser disconnected")
                        break

                    data = msg.get("bytes")
                    if data is not None:
                        audio_bytes_count += len(data)
                        if audio_file:
                            try:
                                audio_file.write(data)
                            except Exception as e:
                                logger.error(f"[{conn}] audio write failed: {e}")
                        await asr_session.send_audio(data)
                        continue

                    text = msg.get("text")
                    if not text:
                        continue

                    try:
                        ctrl = json.loads(text)
                    except json.JSONDecodeError:
                        continue

                    kind = ctrl.get("type")
                    if kind == "pause":
                        await asr_session.pause()
                        logger.info("ASR paused")
                    elif kind == "resume":
                        await asr_session.resume()
                        logger.info("ASR resumed")
                    elif kind == "ping":
                        pass          # keeps the browser link from idling out
            except WebSocketDisconnect:
                logger.info("Browser disconnected")
            except Exception as e:
                logger.error(f"send_audio error: {type(e).__name__}: {e}")
            finally:
                ws_open = False
                await asr_session.finish()

        async def recv_transcript():
            try:
                async for event in asr_session.events():
                    if event.type == "error":
                        await notify_error(event.message or "Transcription service reported an error.")
                        break

                    if event.type == "token_debug" and event.debug:
                        if ws_open:
                            try:
                                await websocket.send_json({"type": "token_debug", **event.debug})
                            except Exception as e:
                                logger.warning(f"token_debug send failed: {e}")
                        continue

                    if event.type == "partial":
                        if ws_open:
                            try:
                                await websocket.send_json({
                                    "type": "partial",
                                    "original": clean_transcript(event.original),
                                    "translated": clean_transcript(event.translated),
                                })
                            except Exception as e:
                                logger.warning(f"Failed to send partial to browser: {e}")
                        continue

                    if event.type == "final":
                        orig_clean = clean_transcript(event.original)
                        trans_clean = clean_transcript(event.translated)
                        if not provider.capabilities.supports_native_translation and orig_clean and (
                            not trans_clean or trans_clean == orig_clean
                        ):
                            trans_clean = await llm_service.translate_to_english(orig_clean)

                        line = {
                            "original": orig_clean,
                            "translated": trans_clean,
                        }
                        if event.speaker:
                            line["speaker"] = event.speaker
                        transcript_lines.append(line)

                        db = next(get_db())
                        save_transcript(db, session_id, transcript_lines, role=role)
                        db.close()
                        logger.debug(f"[{conn}] {len(transcript_lines)} {role} lines saved")
                        if ws_open:
                            try:
                                await websocket.send_json({
                                    "type": "transcript",
                                    "original": line["original"],
                                    "translated": line["translated"],
                                    "speaker": line.get("speaker"),
                                })
                            except Exception as e:
                                logger.warning(f"Failed to send to browser: {e}")
                        continue

                    if event.type == "finished":
                        logger.info(f"ASR session ({provider.name}) finished")
                        break
            except Exception as e:
                logger.error(f"recv_transcript error: {type(e).__name__}: {e}")
                await notify_error("Transcription connection was interrupted. Check your internet connection and try again.")

        await asyncio.gather(send_audio(), recv_transcript())

    except Exception as e:
        logger.error(f"[{conn}] ASR connection failed: {type(e).__name__}: {e}", exc_info=True)
        await notify_error(
            "Couldn't reach the transcription service after several attempts. "
            "Check your internet connection and try again."
        )

    finally:
        await asr_session.close()
        if audio_file:
            try:
                audio_file.close()
            except Exception as e:
                logger.error(f"[{conn}] audio file close failed: {e}")

        # Rule: Save audio along with its transcription; otherwise do not save audio
        has_transcription = any(
            (l.get("original") or "").strip() or (l.get("translated") or "").strip()
            for l in transcript_lines
        )

        stored = None
        if has_transcription and audio_path and audio_path.exists():
            try:
                stored = await audio_archive.finalize(audio_path)
            except Exception as e:
                logger.error(f"[{conn}] audio finalize failed: {e}", exc_info=True)
        else:
            if audio_path and audio_path.exists():
                audio_path.unlink(missing_ok=True)
                logger.warning(f"[{conn}] No transcription produced for {session_id} ({role}). Audio discarded per policy.")

        if has_transcription:
            logger.info(f"[{conn}] Saving transcript: {len(transcript_lines)} {role} lines")
            db = next(get_db())
            try:
                save_transcript(db, session_id, transcript_lines, role=role)
                session = get_session(db, session_id)
                if session:
                    if role == "nurse":
                        if stored:
                            session.nurse_audio_path = str(stored)
                    elif role == "junior_doctor":
                        if stored:
                            session.junior_audio_path = str(stored)
                    else:
                        if stored:
                            session.audio_path = str(stored)
                        if session.status == "started":
                            session.status = "transcribed"
                    db.commit()
            finally:
                db.close()
            logger.info(f"[{conn}] Transcript and audio saved for session {session_id} ({role})")