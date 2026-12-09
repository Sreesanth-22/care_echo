"""Recordings (takes) and every version of their transcripts.

A recording is one Start-to-Stop of one role in a consultation. A network drop
does not start a new one: its audio pieces are all listed in audio_files.

transcript_versions is insert only. The database refuses any UPDATE or DELETE
(trigger transcript_versions_insert_only), and so does the before_flush guard
below, which fails earlier with a clearer error.
"""
import uuid
from sqlalchemy import (Column, String, DateTime, Integer, Float, ForeignKey,
                        CheckConstraint, UniqueConstraint, event, func, text)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Session as DBSession
from database import Base

ROLES = ("nurse", "junior_doctor", "senior_doctor")

# Recording.status
RECORDING = "recording"
FINISHED = "finished"
NO_SPEECH = "no_speech"

# TranscriptVersion.source
LIVE = "live"          # the live captions, saved when the recording ends
BATCH = "batch"        # the second transcription of the whole recording, on Stop
EDITED = "edited"      # a clinician corrected the transcript
LEGACY = "legacy"      # copied from the old per-role session columns


class Recording(Base):
    __tablename__ = "recordings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
                server_default=text("gen_random_uuid()"))
    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="RESTRICT"),
                        nullable=False, index=True)
    note_id = Column(UUID(as_uuid=True), ForeignKey("notes.id", ondelete="SET NULL"),
                     nullable=True, index=True)
    role = Column(String(20), nullable=False)
    take_no = Column(Integer, nullable=False)
    # The browser's id for this recording (sent on every reconnect).
    take_key = Column(String(16))
    recorded_by = Column(String(200))
    started_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ended_at = Column(DateTime(timezone=True))
    duration_s = Column(Float)
    # [{"path": ..., "kind": "live" | "full" | "legacy", "bytes": n, "at": iso}]
    audio_files = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    status = Column(String(20), nullable=False, default=RECORDING, server_default=RECORDING)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("role IN ('nurse', 'junior_doctor', 'senior_doctor')",
                        name="ck_recordings_role"),
        CheckConstraint("status IN ('recording', 'finished', 'no_speech')",
                        name="ck_recordings_status"),
        CheckConstraint("take_no >= 1", name="ck_recordings_take_no"),
        UniqueConstraint("session_id", "role", "take_no", name="uq_recording_take"),
    )


class TranscriptVersion(Base):
    __tablename__ = "transcript_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4,
                server_default=text("gen_random_uuid()"))
    recording_id = Column(UUID(as_uuid=True), ForeignKey("recordings.id", ondelete="RESTRICT"),
                          nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    source = Column(String(20), nullable=False)
    lines = Column(JSONB, nullable=False)
    created_by = Column(String(200))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        CheckConstraint("source IN ('live', 'batch', 'edited', 'legacy')",
                        name="ck_transcript_versions_source"),
        CheckConstraint("version_no >= 1", name="ck_transcript_versions_no"),
        UniqueConstraint("recording_id", "version_no", name="uq_transcript_version"),
    )


class TranscriptVersionLocked(Exception):
    pass


@event.listens_for(DBSession, "before_flush")
def _transcript_versions_are_insert_only(db, flush_context, instances):
    for obj in list(db.dirty):
        if isinstance(obj, TranscriptVersion) and db.is_modified(obj, include_collections=False):
            raise TranscriptVersionLocked("Transcript versions are kept forever and can't be changed.")
    for obj in list(db.deleted):
        if isinstance(obj, TranscriptVersion):
            raise TranscriptVersionLocked("Transcript versions are kept forever and can't be deleted.")
