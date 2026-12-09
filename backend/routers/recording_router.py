"""Takes (recordings) of a consultation, with every transcript version and audio file."""
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session as DBSession

from database import get_db
from models.recording import Recording, TranscriptVersion
from services import audio_archive, live_streams

router = APIRouter(prefix="/api/recordings")

_MEDIA = {".opus": "audio/ogg", ".wav": "audio/wav", ".webm": "audio/webm", ".ogg": "audio/ogg"}


def _iso(dt):
    return dt.isoformat() if dt else None


@router.get("")
def list_takes(session_id: UUID, role: str | None = None, db: DBSession = Depends(get_db)):
    """Every take of the consultation (one role, or all), oldest first."""
    q = db.query(Recording).filter(Recording.session_id == session_id)
    if role:
        q = q.filter(Recording.role == live_streams.normalize_role(role)[0])
    out = []
    for rec in q.order_by(Recording.role, Recording.take_no).all():
        versions = (db.query(TranscriptVersion)
                    .filter(TranscriptVersion.recording_id == rec.id)
                    .order_by(TranscriptVersion.version_no).all())
        out.append({
            "id": str(rec.id), "role": rec.role, "take_no": rec.take_no, "status": rec.status,
            "recorded_by": rec.recorded_by, "started_at": _iso(rec.started_at),
            "ended_at": _iso(rec.ended_at), "duration_s": rec.duration_s,
            "audio": [{"n": i, "kind": a.get("kind"), "bytes": a.get("bytes"),
                       "playable": Path(str(a.get("path", ""))).suffix.lower() in _MEDIA}
                      for i, a in enumerate(rec.audio_files or [])],
            "versions": [{"version_no": v.version_no, "source": v.source, "created_at": _iso(v.created_at),
                          "created_by": v.created_by, "lines": v.lines} for v in versions],
        })
    return {"takes": out}


@router.get("/{recording_id}/audio/{n}")
def take_audio(recording_id: UUID, n: int, request: Request, db: DBSession = Depends(get_db)):
    rec = db.get(Recording, recording_id)
    files = (rec.audio_files or []) if rec else []
    if not (0 <= n < len(files)):
        raise HTTPException(status_code=404, detail="No such audio file")
    path = Path(str(files[n].get("path", "")))
    if not path.is_file() or not audio_archive.is_inside_archive(path):
        raise HTTPException(status_code=404, detail="Audio file is not available")
    media = _MEDIA.get(path.suffix.lower())
    if media is None:
        raise HTTPException(status_code=415, detail="Raw audio (not converted); it can't be played here")
    return audio_archive.range_file_response(path, request, media_type=media, filename=path.name)
