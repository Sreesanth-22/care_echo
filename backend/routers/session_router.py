from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Query, Request
from sqlalchemy.orm import Session as DBSession
from database import get_db
from schemas.session_schemas import SessionCreate, SessionResponse, SessionUpdate
from services import session_service, audio_archive, note_service, llm_service, speaker_service
from pydantic import BaseModel

router = APIRouter(prefix="/api/sessions")


class TranslateTextRequest(BaseModel):
    text: str


@router.post("/translate")
async def translate_text(req: TranslateTextRequest):
    """Translate Tamil or code-mixed transcript to natural English."""
    if not req.text or not req.text.strip():
        return {"english_translation": ""}
    translated = await llm_service.translate_to_english(req.text)
    return {"english_translation": translated}


@router.get("", response_model=list[SessionResponse])
def list_sessions(
    limit: int = Query(default=100, le=500),
    offset: int = 0,
    db: DBSession = Depends(get_db),
):
    return session_service.list_sessions(db, limit=limit, offset=offset)


@router.post("", response_model=SessionResponse)
def create(data: SessionCreate, db: DBSession = Depends(get_db)):
    try:
        session = session_service.create_session(db, data)
        return session
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{session_id}", response_model=SessionResponse)
def get(session_id: str, db: DBSession = Depends(get_db)):
    session = session_service.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@router.get("/{session_id}/transcripts")
def get_session_transcripts(session_id: str, db: DBSession = Depends(get_db)):
    """Fetch transcripts directly from database for a consultation session."""
    session = session_service.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    note = note_service.get_visit_note(db, session.uhid, session.template_id)
    saved_norm = (note.field_values.get("__normalized_notes__") or {}) if note and note.field_values else {}

    jr_norm = saved_norm.get("junior") or ""
    sr_norm = saved_norm.get("senior") or ""

    return {
        "session_id": str(session.id),
        "uhid": session.uhid,
        "nurse": {
            "transcript_lines": session.nurse_transcript or [],
            "verbatim_transcript": speaker_service.format_display_lines(session.nurse_transcript, "original"),
            "english_translation": speaker_service.format_display_lines(session.nurse_transcript, "translated"),
            "medically_normalized_text": "",
        },
        "junior_doctor": {
            "transcript_lines": session.junior_transcript or [],
            "verbatim_transcript": speaker_service.format_display_lines(session.junior_transcript, "original"),
            "english_translation": speaker_service.format_display_lines(session.junior_transcript, "translated"),
            "medically_normalized_text": jr_norm,
        },
        "senior_doctor": {
            "transcript_lines": session.transcript or [],
            "verbatim_transcript": speaker_service.format_display_lines(session.transcript, "original"),
            "english_translation": speaker_service.format_display_lines(session.transcript, "translated"),
            "medically_normalized_text": sr_norm,
        },
    }


@router.patch("/{session_id}", response_model=SessionResponse)
def update_session(session_id: str, data: SessionUpdate, db: DBSession = Depends(get_db)):
    """Synchronize session uhid, template_id and/or patient_name when updated."""
    session = session_service.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    old_uhid = session.uhid
    if data.uhid and data.uhid.strip() and data.uhid.strip() != old_uhid:
        new_uhid = data.uhid.strip()
        session.uhid = new_uhid
        from models.note import Note
        notes = db.query(Note).filter(Note.uhid == old_uhid).all()
        for n in notes:
            if str(session.id) in n.session_ids:
                existing_target = db.query(Note).filter(
                    Note.uhid == new_uhid,
                    Note.visit_date == n.visit_date,
                    Note.template_id == n.template_id,
                    Note.id != n.id,
                ).first()
                if existing_target:
                    existing_target.field_values = {**existing_target.field_values, **n.field_values}
                    if str(session.id) not in existing_target.session_ids:
                        existing_target.session_ids = existing_target.session_ids + [str(session.id)]
                    db.delete(n)
                else:
                    n.uhid = new_uhid

    if data.template_id:
        session.template_id = data.template_id
    if data.patient_name is not None:
        session.patient_name = data.patient_name
    db.commit()
    db.refresh(session)
    return session


@router.post("/{session_id}/audio")
async def save_audio(
    session_id: str,
    audio: UploadFile = File(...),
    type: str = Form("doctor"),
    username: str = Form("User"),
    role: str = Form("DOCTOR"),
    language: str = Form("ta-en_code_mixed"),
    conversation_type: str = Form("outpatient"),
    audio_quality: str = Form("clean"),
    speaker_count: int = Form(2),
    db: DBSession = Depends(get_db),
):
    """Save consultation audio and register in AI dataset corpus."""
    session = session_service.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    audio_bytes = await audio.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio file")

    ext = "wav"
    if audio.filename and "." in audio.filename:
        ext = audio.filename.rsplit(".", 1)[-1].lower()

    # Save audio file (overwrites existing filename if re-recorded for this role)
    filename_prefix = f"{session_id}_{type}"
    saved_path = audio_archive.save_batch_audio(filename_prefix, audio_bytes, ext=ext)

    if type == "nurse":
        if session.nurse_audio_path and session.nurse_audio_path != str(saved_path):
            try:
                old_p = Path(session.nurse_audio_path)
                if old_p.exists() and old_p != saved_path:
                    old_p.unlink()
            except Exception:
                pass
        session.nurse_audio_path = str(saved_path)
    elif type in ("junior_doctor", "junior"):
        if session.junior_audio_path and session.junior_audio_path != str(saved_path):
            try:
                old_p = Path(session.junior_audio_path)
                if old_p.exists() and old_p != saved_path:
                    old_p.unlink()
            except Exception:
                pass
        session.junior_audio_path = str(saved_path)
    else:
        # Senior doctor / default doctor
        if session.audio_path and session.audio_path != str(saved_path):
            try:
                old_p = Path(session.audio_path)
                if old_p.exists() and old_p != saved_path:
                    old_p.unlink()
            except Exception:
                pass
        session.audio_path = str(saved_path)

    db.commit()

    return {
        "status": "ok",
        "type": type,
        "audio_path": str(saved_path),
        "bytes": len(audio_bytes),
    }


@router.get("/{session_id}/audio")
def get_audio(
    session_id: str,
    request: Request,
    type: str = Query(default="doctor"),
    db: DBSession = Depends(get_db),
):
    """Serve the archived recording (doctor or nurse) with HTTP Range support for seeking."""
    session = session_service.get_session(db, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    if type == "nurse":
        target_path = session.nurse_audio_path or session.audio_path
    elif type in ("junior", "junior_doctor"):
        target_path = session.junior_audio_path or session.audio_path
    else:
        target_path = session.audio_path

    if not target_path:
        raise HTTPException(status_code=404, detail=f"No {type} recording for this session")

    path = Path(target_path)
    if not path.is_file() or not audio_archive.is_inside_archive(path):
        raise HTTPException(status_code=404, detail="Recording is no longer available")

    media = (
        "audio/wav"
        if path.suffix == ".wav"
        else "audio/ogg"
        if path.suffix == ".opus"
        else "audio/webm"
        if path.suffix == ".webm"
        else "application/octet-stream"
    )
    return audio_archive.range_file_response(path, request, media_type=media, filename=path.name)
