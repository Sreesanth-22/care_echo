import uuid
from sqlalchemy import (Column, String, Date, DateTime, Integer, Text, ForeignKey,
                        CheckConstraint, Index, UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from database import Base

# Note.status values. Only "signed" freezes a note.
DRAFT = "draft"
SIGNED = "signed"
# A signed note reopened for changes (re-sign). Editable like a draft; its signed
# copies stay in note_versions.
AMENDED = "amended"
NOTE_STATUSES = (DRAFT, SIGNED, AMENDED)


class Note(Base):
    __tablename__ = "notes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    uhid = Column(String(50), nullable=False)
    visit_date = Column(Date, nullable=False)
    template_id = Column(String(100), nullable=False)
    session_ids = Column(JSONB, nullable=False, default=list)
    field_values = Column(JSONB, nullable=False, default=dict)
    jr_field_values = Column(JSONB, nullable=False, default=dict)
    locked_fields = Column(JSONB, nullable=False, default=list)
    source_map = Column(JSONB, nullable=False, default=dict)
    ambiguities = Column(JSONB, nullable=False, default=dict)
    safety_flags = Column(JSONB)
    approvals = Column(JSONB, nullable=False, default=dict)
    # Per role: how far through its transcript the live draft has read, so a
    # failed or cut-off draft cycle is retried instead of skipped.
    # {"junior_doctor": {"upto": 12, "last": "<text of line 11>"}}
    draft_progress = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # Clinicians' picks for unclear terms, this visit only (see term_service).
    term_picks = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # Values two recordings disagree on, per field: the candidates (value, role,
    # take, transcript lines) and, once picked, who chose which and when.
    # Resolved entries stay for audit.
    conflicts = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    # "signed" once the senior doctor signs: the note is then frozen and a copy
    # of what was signed is kept in note_versions. Notes signed before this
    # column existed stay "draft" (editable), by decision.
    status = Column(String(20), nullable=False, default=DRAFT, server_default=DRAFT)
    signed_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        # One open note per patient, template and day. A signed note no longer
        # counts, so a second visit the same day after sign-off starts a new note
        # instead of joining (and being refused by) the signed one.
        Index("uq_note_visit_open", "uhid", "visit_date", "template_id", unique=True,
              postgresql_where=text("status <> 'signed'")),
        CheckConstraint("status IN ('draft', 'signed', 'amended')", name="ck_notes_status"),
    )


class NoteVersion(Base):
    """A frozen copy of a note: when it is signed, reopened or re-signed (and,
    from the multi-recording work on, at other checkpoints). Rows are only ever
    added, never updated."""

    __tablename__ = "note_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # RESTRICT: a note that has a signed copy can never be deleted.
    note_id = Column(UUID(as_uuid=True), ForeignKey("notes.id", ondelete="RESTRICT"),
                     nullable=False, index=True)
    version_no = Column(Integer, nullable=False)
    uhid = Column(String(50), nullable=False)
    visit_date = Column(Date, nullable=False)
    template_id = Column(String(100), nullable=False)
    field_values = Column(JSONB, nullable=False)
    jr_field_values = Column(JSONB, nullable=False)
    locked_fields = Column(JSONB, nullable=False)
    term_picks = Column(JSONB, nullable=False)
    approvals = Column(JSONB, nullable=False)
    signed_by = Column(String(200))
    signed_role = Column(String(20))
    reason = Column(Text)
    # The recording whose draft led to this copy, if any.
    recording_id = Column(UUID(as_uuid=True), ForeignKey("recordings.id", ondelete="RESTRICT"),
                          nullable=True)
    source_map = Column(JSONB)
    conflicts = Column(JSONB)
    created_by = Column(String(200))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("note_id", "version_no", name="uq_note_version"),
    )
