from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session as DBSession
from database import get_db
from schemas.session_schemas import SessionCreate, SessionResponse, SessionUpdate
from services import session_service, audio_archive, note_service, speaker_service

router = APIRouter(prefix="/api/sessions")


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

    note = note_service.get_note_for_session(db, session)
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

    if data.uhid and data.uhid.strip():
        try:
            note_service.change_uhid(db, session, data.uhid)
        except note_service.NoteLocked as e:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(e))

    if data.template_id:
        session.template_id = data.template_id
    if data.patient_name is not None:
        session.patient_name = data.patient_name
    db.commit()
    db.refresh(session)
    return session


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
