import asyncio
import io
import re
import logging
import wave
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from services.session_service import get_session
from database import get_db
from services.batch_stt_service import transcribe_audio
from services.transcript_service import save_transcript, role_lines
from services.cleanup_service import clean_transcript, normalize_medical_terms
from services import audio_archive, live_streams, recording_service, speaker_service
from models.recording import BATCH

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/batch")


def _book_take(db, session, role, take: dict, batch_lines: list) -> None:
    """Stop: add the re-transcription as the take's newest version, list the
    full audio under it and mark it finished. In a savepoint, so a failure here
    never blocks saving the transcript itself."""
    try:
        with db.begin_nested():
            rec = recording_service.find_take(db, session.id, role, take.get("key"))
            if rec is None:
                logger.warning(f"Stop for {session.id} ({role}): no open take found")
                return
            if batch_lines:
                recording_service.add_version(db, rec.id, BATCH, batch_lines,
                                              by=getattr(session, "username", None))
            if take.get("audio"):
                recording_service.add_audio(db, rec.id, take["audio"], "full")
            latest = recording_service.latest_version(db, rec.id)
            has_lines = bool(batch_lines) or bool(latest is not None and latest.lines)
            recording_service.finish(db, rec.id, has_lines, take.get("duration_s"),
                                     note_id=getattr(session, "note_id", None))
    except Exception as e:
        logger.error(f"Take bookkeeping failed for {session.id} ({role}): {type(e).__name__}: {e}",
                     exc_info=True)


def _wrap_pcm_as_wav(pcm_bytes: bytes, sample_rate: int = 16000) -> bytes:
    """Wrap raw 16-bit mono PCM in a standard RIFF/WAVE header for batch STT."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


async def _run_and_save_batch(
    db,
    session,
    session_id: str,
    audio_bytes: bytes,
    ext: str,
    recording_type: str,
    username: str,
    role: str,
    base_count: int | None = None,
    take: dict | None = None,
) -> dict:
    """Run Soniox batch STT+translation, persist transcript & normalized note, and return payload."""
    logger.info(
        f"Batch transcribe: session={session_id}, type={recording_type}, dept={session.department}, format={ext}, bytes={len(audio_bytes)}"
    )
    try:
        lines = await transcribe_audio(
            audio_bytes, file_format=ext, department=session.department
        )
    except RuntimeError as e:
        err_msg = str(e)
        logger.error(
            f"Transcription failed for session {session_id}: {type(e).__name__}: {err_msg}",
            exc_info=True,
        )
        status_code = (
            402
            if "balance exhausted" in err_msg.lower() or "payment" in err_msg.lower()
            else 502
        )
        raise HTTPException(status_code=status_code, detail=f"Soniox error: {err_msg}")

    for line in lines:
        line["translated"] = clean_transcript(line.get("translated") or "")

    # The live connection for this role may still be saving its last lines.
    # Let it finish first, or its save could land on top of this one.
    live_role, _ = live_streams.normalize_role(recording_type)
    await live_streams.stop_and_wait(session_id, live_role)
    db.refresh(session)

    if take is not None:
        _book_take(db, session, live_role, take, lines)

    if not lines:
        # Nothing recognised: keep the live transcript as it is (saving an empty
        # list here used to wipe the role's transcript).
        logger.warning(f"Batch produced no lines for session {session_id} ({recording_type}); live transcript kept")
        db.commit()     # the take's bookkeeping, if any
        return {"transcript": [], "type": recording_type, "verbatim_text": "",
                "english_text": "", "medically_normalized": ""}

    # The browser sends only the audio of the recording that just stopped. Keep
    # the role's lines from earlier recordings (the first `base_count` lines) and
    # replace only this recording's lines, instead of the whole transcript.
    if base_count is not None and base_count > 0:
        earlier = role_lines(session, recording_type)
        lines = earlier[: min(base_count, len(earlier))] + lines

    save_transcript(db, session_id, lines, role=recording_type)

    if session.status == "started":
        session.status = "transcribed"

    verbatim_text = speaker_service.format_display_lines(lines, "original")
    english_text = speaker_service.format_display_lines(lines, "translated")
    medically_normalized = normalize_medical_terms(english_text or verbatim_text)

    db.commit()
    logger.info(f"Batch saved: {len(lines)} lines for session {session_id} ({recording_type})")
    return {
        "transcript": lines,
        "type": recording_type,
        "verbatim_text": verbatim_text,
        "english_text": english_text,
        "medically_normalized": medically_normalized,
    }


@router.post("/transcribe")
async def transcribe(
    session_id: str = Form(...),
    audio: UploadFile = File(...),
    recording_type: str = Form("doctor", alias="type"),
    username: str = Form("User"),
    role: str = Form("DOCTOR"),
    base_count: int | None = Form(None),
    take: str | None = Form(None),
):
    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio file")

    db = next(get_db())
    try:
        session = get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        ext = "wav"
        if audio.filename and "." in audio.filename:
            ext = audio.filename.rsplit(".", 1)[-1].lower()

        # Keep the browser's full copy of this recording before transcribing:
        # it has the audio from any stretch the live connection was down.
        _, suffix = live_streams.normalize_role(recording_type)
        take_id = take if take and re.fullmatch(r"[A-Za-z0-9]{1,16}", take) else ""
        kept = None
        try:
            kept = await asyncio.to_thread(audio_archive.keep_upload, session_id, audio_bytes,
                                           suffix, take_id, ext)
        except Exception as e:
            logger.error(f"Could not keep uploaded audio for {session_id} ({recording_type}): {e}",
                         exc_info=True)

        duration = (len(audio_bytes) - 44) / 32000 if ext == "wav" and len(audio_bytes) > 44 else None
        return await _run_and_save_batch(
            db, session, session_id, audio_bytes, ext, recording_type, username, role,
            base_count=base_count,
            take={"key": take_id or None, "audio": kept, "duration_s": duration},
        )
    finally:
        db.close()


@router.post("/retranscribe")
async def retranscribe_stored(
    session_id: str = Form(...),
    recording_type: str = Form("doctor", alias="type"),
    username: str = Form("User"),
    role: str = Form("DOCTOR"),
):
    """Re-transcribe and translate the already-stored consultation audio on disk."""
    db = next(get_db())
    try:
        session = get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        if recording_type == "nurse":
            target_path = session.nurse_audio_path
        elif recording_type in ("junior", "junior_doctor"):
            target_path = session.junior_audio_path
        else:
            target_path = session.audio_path

        if not target_path:
            raise HTTPException(status_code=404, detail=f"No stored {recording_type} recording found for this session")

        path = Path(target_path)
        if not path.is_file() or not audio_archive.is_inside_archive(path):
            raise HTTPException(status_code=404, detail="Stored recording is no longer available")

        audio_bytes = path.read_bytes()
        if not audio_bytes:
            raise HTTPException(status_code=400, detail="Stored audio file is empty")

        ext = path.suffix.lstrip(".").lower() or "wav"
        if ext == "pcm":
            audio_bytes = _wrap_pcm_as_wav(audio_bytes)
            ext = "wav"

        return await _run_and_save_batch(
            db, session, session_id, audio_bytes, ext, recording_type, username, role
        )
    finally:
        db.close()
