"""Recordings (takes) and their transcript versions.

Every press of Start makes a new take for that role. A reconnect after a
network drop carries the same take key, so it joins the same take. A take's
lines are the end of the role's transcript: takes are appended in order, so
the current take always starts where the earlier ones end.

Versions are only ever added (the database refuses changes):
- "live":  the live captions, saved when a connection ends (again after a
           reconnect, only if the lines changed).
- "batch": the re-transcription of the whole recording on Stop.

These calls are bookkeeping next to the transcript the app already saves, so
callers log a failure and carry on: a bookkeeping error must never stop the
live captions or lose the transcript itself.
"""
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session as DBSession

from models.recording import (Recording, TranscriptVersion, RECORDING, FINISHED, NO_SPEECH,
                              LIVE, BATCH)

logger = logging.getLogger(__name__)


def _now():
    return datetime.now(timezone.utc)


def latest_version(db: DBSession, recording_id) -> TranscriptVersion | None:
    return (db.query(TranscriptVersion)
            .filter(TranscriptVersion.recording_id == recording_id)
            .order_by(TranscriptVersion.version_no.desc())
            .first())


def start_or_resume(db: DBSession, session, role: str, take_key: str | None,
                    role_line_count: int) -> tuple[Recording, int]:
    """The take this connection belongs to, and the index of its first line in
    the role's transcript. Commits."""
    rec = None
    if take_key:
        rec = (db.query(Recording)
               .filter(Recording.session_id == session.id, Recording.role == role,
                       Recording.take_key == take_key)
               .first())
    if rec is not None:
        latest = latest_version(db, rec.id)
        saved = len(latest.lines) if latest is not None and isinstance(latest.lines, list) else 0
        if rec.status != RECORDING:
            rec.status = RECORDING
            rec.ended_at = None
        db.commit()
        return rec, max(0, role_line_count - saved)

    last = (db.query(func.max(Recording.take_no))
            .filter(Recording.session_id == session.id, Recording.role == role)
            .scalar()) or 0
    rec = Recording(id=uuid.uuid4(), session_id=session.id, note_id=session.note_id, role=role,
                    take_no=last + 1, take_key=take_key or None,
                    recorded_by=getattr(session, "username", None),
                    started_at=_now(), status=RECORDING, audio_files=[])
    db.add(rec)
    db.commit()
    return rec, role_line_count


def add_version(db: DBSession, recording_id, source: str, lines: list,
                by: str | None = None) -> TranscriptVersion | None:
    """Add a version unless it is identical to the newest one. Does not commit."""
    latest = latest_version(db, recording_id)
    if latest is not None and latest.lines == lines:
        return None
    ver = TranscriptVersion(recording_id=recording_id,
                            version_no=(latest.version_no if latest else 0) + 1,
                            source=source, lines=list(lines), created_by=by)
    db.add(ver)
    return ver


def add_audio(db: DBSession, recording_id, path, kind: str) -> None:
    """List an audio file under the take. Does not commit."""
    rec = db.get(Recording, recording_id)
    if rec is None or not path:
        return
    entry = {"path": str(path), "kind": kind, "at": _now().isoformat()}
    try:
        from pathlib import Path
        entry["bytes"] = Path(path).stat().st_size
    except OSError:
        pass
    rec.audio_files = list(rec.audio_files or []) + [entry]


def finish(db: DBSession, recording_id, has_lines: bool, duration_s: float | None = None,
           note_id=None) -> None:
    """Mark the take ended (Stop). Does not commit."""
    rec = db.get(Recording, recording_id)
    if rec is None:
        return
    rec.status = FINISHED if has_lines else NO_SPEECH
    rec.ended_at = _now()
    if duration_s is not None:
        rec.duration_s = round(duration_s, 1)
    if rec.note_id is None and note_id is not None:
        rec.note_id = note_id


def find_take(db: DBSession, session_id, role: str, take_key: str | None) -> Recording | None:
    """The take a Stop belongs to: by its key, else the newest open take."""
    q = db.query(Recording).filter(Recording.session_id == session_id, Recording.role == role)
    if take_key:
        rec = q.filter(Recording.take_key == take_key).first()
        if rec is not None:
            return rec
    return q.filter(Recording.status == RECORDING).order_by(Recording.take_no.desc()).first()


def take_bounds(db: DBSession, session_id, role: str, total_lines: int) -> list[dict]:
    """Where each take's lines sit in the role's transcript, oldest first:
    [{"take_no", "recording_id", "status", "start", "end"}].

    Takes are appended in order, so each starts where the previous one ends;
    a take's length is its newest version (the take still recording runs to
    the end of the transcript)."""
    recs = (db.query(Recording)
            .filter(Recording.session_id == session_id, Recording.role == role)
            .order_by(Recording.take_no.asc()).all())
    out, cum = [], 0
    for i, rec in enumerate(recs):
        latest = latest_version(db, rec.id)
        n = len(latest.lines) if latest is not None and isinstance(latest.lines, list) else 0
        end = cum + n
        if i == len(recs) - 1:
            end = max(end, total_lines)
        out.append({"take_no": rec.take_no, "recording_id": str(rec.id), "status": rec.status,
                    "start": cum, "end": end})
        cum += n
    return out


def take_at(bounds: list[dict], index: int) -> dict | None:
    """The take that line `index` belongs to (the last take for anything past the end)."""
    if not bounds:
        return None
    for b in bounds:
        if b["start"] <= index < b["end"]:
            return b
    return bounds[-1] if index >= bounds[-1]["start"] else bounds[0]
