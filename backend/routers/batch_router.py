import io
import logging
import wave
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from services.session_service import get_session
from database import get_db
from services.batch_stt_service import transcribe_audio
from services.transcript_service import save_transcript
from services.cleanup_service import clean_transcript, normalize_medical_terms
from services.llm_service import normalize_transcript_with_qwen
from services import audio_archive, speaker_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/batch")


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
    type: str,
    username: str,
    role: str,
) -> dict:
    """Run Soniox batch STT+translation, persist transcript & normalized note, and return payload."""
    logger.info(
        f"Batch transcribe: session={session_id}, type={type}, dept={session.department}, format={ext}, bytes={len(audio_bytes)}"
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

    save_transcript(db, session_id, lines, role=type)

    if session.status == "started":
        session.status = "transcribed"

    verbatim_text = speaker_service.format_display_lines(lines, "original")
    english_text = speaker_service.format_display_lines(lines, "translated")

    medically_normalized = ""
    try:
        source_for_normalization = english_text or verbatim_text
        medically_normalized = await normalize_transcript_with_qwen(source_for_normalization)
    except Exception as qwen_err:
        logger.warning(f"Qwen normalization error, falling back: {qwen_err}")

    if not medically_normalized:
        medically_normalized = normalize_medical_terms(english_text or verbatim_text)

    db.commit()
    logger.info(f"Batch saved: {len(lines)} lines for session {session_id} ({type})")
    return {
        "transcript": lines,
        "type": type,
        "verbatim_text": verbatim_text,
        "english_text": english_text,
        "medically_normalized": medically_normalized,
    }


@router.post("/transcribe")
async def transcribe(
    session_id: str = Form(...),
    audio: UploadFile = File(...),
    type: str = Form("doctor"),
    username: str = Form("User"),
    role: str = Form("DOCTOR"),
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

        return await _run_and_save_batch(
            db, session, session_id, audio_bytes, ext, type, username, role
        )
    finally:
        db.close()


@router.post("/retranscribe")
async def retranscribe_stored(
    session_id: str = Form(...),
    type: str = Form("doctor"),
    username: str = Form("User"),
    role: str = Form("DOCTOR"),
):
    """Re-transcribe and translate the already-stored consultation audio on disk."""
    db = next(get_db())
    try:
        session = get_session(db, session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")

        if type == "nurse":
            target_path = session.nurse_audio_path
        elif type in ("junior", "junior_doctor"):
            target_path = session.junior_audio_path
        else:
            target_path = session.audio_path

        if not target_path:
            raise HTTPException(status_code=404, detail=f"No stored {type} recording found for this session")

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
            db, session, session_id, audio_bytes, ext, type, username, role
        )
    finally:
        db.close()
