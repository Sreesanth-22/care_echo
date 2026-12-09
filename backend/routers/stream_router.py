import asyncio
import json
import logging
import re
import uuid
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from services.transcript_service import save_transcript, needs_translation, mark_translation, role_lines
from database import get_db
from services.session_service import get_session
from services.cleanup_service import clean_transcript
from services import audio_archive, live_streams, llm_service, recording_service
from models.recording import LIVE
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


def _save_lines(session_id, lines, role):
    """Blocking DB write, run in a worker thread so live audio never waits on it."""
    db = next(get_db())
    try:
        save_transcript(db, session_id, lines, role=role)
    finally:
        db.close()


def _save_final(session_id, lines, role, recording_id, take_start, by):
    """The connection's last transcript save, then the take's live version.

    The transcript is committed first, on its own: if the version bookkeeping
    fails, the transcript is still saved."""
    _save_lines(session_id, lines, role)
    take_lines = lines[take_start:]
    if recording_id is None or not take_lines:
        return
    db = next(get_db())
    try:
        recording_service.add_version(db, recording_id, LIVE, take_lines, by=by)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"live transcript version for recording {recording_id} not saved: {e}",
                     exc_info=True)
    finally:
        db.close()


def _finish_recording(session_id, role, stored, has_transcription, recording_id=None):
    """Store the audio path and mark the visit transcribed.

    The transcript itself is saved before this (and before the audio is
    transcoded), so a reconnect waiting on this connection is not held up by
    ffmpeg. This never writes transcript lines: a newer connection may have
    saved more since.
    """
    db = next(get_db())
    try:
        session = get_session(db, session_id)
        if session:
            column = {"nurse": "nurse_audio_path",
                      "junior_doctor": "junior_audio_path"}.get(role, "audio_path")
            # The column holds one file per role (the recordings table replaces
            # it later). A piece with no speech only fills an empty column, so it
            # never hides the recording that has the consultation in it.
            if stored and (has_transcription or not getattr(session, column)):
                setattr(session, column, str(stored))
            if role == "senior_doctor" and has_transcription and session.status == "started":
                session.status = "transcribed"
        if stored and recording_id is not None:
            try:
                recording_service.add_audio(db, recording_id, stored, "live")
            except Exception as e:
                logger.error(f"audio not listed under recording {recording_id}: {e}")
        db.commit()
    finally:
        db.close()


_TAKE_ID = re.compile(r"[A-Za-z0-9]{1,16}")


@router.websocket("/stream/{session_id}")
async def audio_stream(websocket: WebSocket, session_id: str):
    await websocket.accept()
    conn = uuid.uuid4().hex[:6]

    role, suffix = live_streams.normalize_role(websocket.query_params.get("type"))
    provider_name = websocket.query_params.get("asr_provider")
    # The browser names each recording (Start to Stop) with one id and sends it
    # again on every reconnect, so the audio pieces of one recording share it.
    take = websocket.query_params.get("take") or ""
    if not _TAKE_ID.fullmatch(take):
        take = ""

    logger.info(f"[{conn}] WebSocket accepted for session {session_id} (role={role}, take={take or '-'})")

    # A reconnect replaces the earlier connection for this role. Stop that one
    # and let its last transcript save finish before reading the transcript,
    # or its late save would overwrite what this connection adds.
    await live_streams.stop_and_wait(session_id, role)
    live = live_streams.register(session_id, role)

    # From here on the registration must always be released, or the next
    # reconnect for this role would wait for it in vain.
    try:
        db = next(get_db())
        session = get_session(db, session_id)
        if not session:
            db.close()
            live_streams.release(session_id, role, live)
            logger.warning(f"[{conn}] Session not found: {session_id}")
            await websocket.close(code=4004, reason="Session not found")
            return

        # A new Start (or a reconnect) for this role continues its saved transcript
        # instead of starting an empty one, which used to overwrite everything said
        # before. `take_base` is where this connection's own lines begin.
        # Read before any commit below (a commit expires the loaded row).
        department = session.department
        earlier_lines = role_lines(session, role)
        take_base = len(earlier_lines)

        # Each Start is a new take; a reconnect (same take key) joins its take.
        recording_id, take_start = None, take_base
        recorded_by = getattr(session, "username", None)
        try:
            rec, take_start = recording_service.start_or_resume(
                db, session, role, take or None, take_base)
            recording_id = rec.id
            logger.info(f"[{conn}] {role} take {rec.take_no} (lines from {take_start})")
        except Exception as e:
            logger.error(f"[{conn}] could not record the take: {type(e).__name__}: {e}")
            try:
                db.rollback()
            except Exception:
                pass

        if role == "senior_doctor" and session.status == "transcribed":
            session.status = "started"
            db.commit()
            db.refresh(session)
        db.close()

        try:
            await websocket.send_json({
                "type": "history",
                "base": take_base,
                "lines": [
                    {
                        "original": l.get("original") or "",
                        "translated": l.get("translated") or "",
                        "speaker": l.get("speaker"),
                        "translation_failed": bool(l.get("translation_failed")),
                    }
                    for l in earlier_lines
                ],
            })
        except Exception as e:
            logger.warning(f"[{conn}] could not send saved transcript to browser: {e}")

        provider = get_realtime_asr(provider_name)
        asr_session = provider.create_session(ASRSessionConfig(department=department))
    except BaseException:
        live_streams.release(session_id, role, live)
        raise

    # Recording is best-effort: raw PCM is stored temporarily and only finalized
    # if valid transcription lines are produced.
    audio_path, audio_file = None, None
    try:
        audio_path, audio_file = audio_archive.open_recording(session_id, suffix=suffix, take=take)
    except Exception as e:
        logger.error(f"[{conn}] could not open audio archive: {e}")

    transcript_lines = list(earlier_lines)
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

    # Transcript lines are saved by one background writer: each new line just
    # marks the transcript dirty, and the writer saves the latest copy in a
    # thread. Bursts collapse into one write, and writes never overlap or land
    # out of order.
    save_wanted = asyncio.Event()
    saver_stopping = False

    async def save_lines_in_background():
        while True:
            await save_wanted.wait()
            save_wanted.clear()
            if saver_stopping:
                return
            snapshot = list(transcript_lines)
            try:
                await asyncio.to_thread(_save_lines, session_id, snapshot, role)
                logger.debug(f"[{conn}] {len(snapshot)} {role} lines saved")
            except Exception as e:
                logger.error(f"[{conn}] transcript save failed: {type(e).__name__}: {e}")

    saver = asyncio.create_task(save_lines_in_background())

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
            except asyncio.CancelledError:
                # A newer connection for this role took over, or Stop's final
                # transcription is waiting. End this one cleanly.
                logger.info(f"[{conn}] Connection replaced; finishing it")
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
                        # Any provider can drop a line's translation; retry it once with
                        # the LLM and flag it if that fails too, rather than letting
                        # Tamil text pass as the English the draft reads.
                        if needs_translation(orig_clean, trans_clean) or (
                            not provider.capabilities.supports_native_translation
                            and orig_clean and not trans_clean
                        ):
                            trans_clean, _ok = await llm_service.translate_to_english_checked(orig_clean)

                        line = mark_translation({
                            "original": orig_clean,
                            "translated": trans_clean,
                        })
                        if event.speaker:
                            line["speaker"] = event.speaker
                        transcript_lines.append(line)
                        save_wanted.set()
                        if ws_open:
                            try:
                                await websocket.send_json({
                                    "type": "transcript",
                                    "original": line["original"],
                                    "translated": line["translated"],
                                    "speaker": line.get("speaker"),
                                    "translation_failed": bool(line.get("translation_failed")),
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

        send_task = asyncio.create_task(send_audio())
        live.send_task = send_task
        await asyncio.gather(send_task, recv_transcript())

    except Exception as e:
        logger.error(f"[{conn}] ASR connection failed: {type(e).__name__}: {e}", exc_info=True)
        await notify_error(
            "Couldn't reach the transcription service after several attempts. "
            "Check your internet connection and try again."
        )

    finally:
        # Let an in-flight write finish before the final save, so an older
        # copy can never land on top of the complete transcript.
        saver_stopping = True
        save_wanted.set()
        try:
            await saver
        except Exception:
            pass
        await asr_session.close()
        if audio_file:
            try:
                audio_file.close()
            except Exception as e:
                logger.error(f"[{conn}] audio file close failed: {e}")

        # Only this connection's own lines count: the earlier ones were saved already.
        has_transcription = any(
            (l.get("original") or "").strip() or (l.get("translated") or "").strip()
            for l in transcript_lines[take_base:]
        )

        # Save the transcript first, then let a waiting reconnect go ahead.
        try:
            if has_transcription:
                logger.info(f"[{conn}] Saving transcript: {len(transcript_lines)} {role} lines")
                await asyncio.to_thread(_save_final, session_id, list(transcript_lines), role,
                                        recording_id, take_start, recorded_by)
        except Exception as e:
            logger.error(f"[{conn}] final transcript save failed: {type(e).__name__}: {e}", exc_info=True)
        finally:
            live_streams.release(session_id, role, live)

        # Every recording is kept (it is the hospital's dataset), also when no
        # speech was transcribed. Each connection has its own file, so nothing
        # earlier is overwritten. finalize() drops only an empty file.
        stored = None
        if audio_path and audio_path.exists():
            try:
                stored = await audio_archive.finalize(audio_path)
            except Exception as e:
                logger.error(f"[{conn}] audio finalize failed: {e}", exc_info=True)
            if stored and not has_transcription:
                logger.warning(f"[{conn}] No transcription produced for {session_id} ({role}); "
                               f"audio kept at {stored}")

        if stored or has_transcription:
            try:
                await asyncio.to_thread(_finish_recording, session_id, role, stored, has_transcription,
                                        recording_id)
            except Exception as e:
                logger.error(f"[{conn}] saving audio path failed: {type(e).__name__}: {e}", exc_info=True)
