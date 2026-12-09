import uuid
from sqlalchemy import Column, String, DateTime, Text, ForeignKey, CheckConstraint, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from database import Base


class Session(Base):
    __tablename__ = "sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    uhid = Column(String(50), nullable=False)
    username = Column(String(200), nullable=False)
    role = Column(String(20), nullable=False)
    template_id = Column(String(100), nullable=False)
    department = Column(String(100))
    status = Column(String(20), default="started")
    transcript = Column(JSONB)
    audio_path = Column(Text)
    patient_name = Column(String(200), nullable=True)
    custom_field_name = Column(String(100), nullable=True)
    custom_field_value = Column(String(200), nullable=True)
    nurse_audio_path = Column(Text, nullable=True)
    nurse_transcript = Column(JSONB, nullable=True)
    junior_audio_path = Column(Text, nullable=True)
    junior_transcript = Column(JSONB, nullable=True)
    # The note this consultation writes to. Notes used to be found by
    # (uhid, template, today), which stopped matching at midnight.
    note_id = Column(UUID(as_uuid=True), ForeignKey("notes.id", ondelete="SET NULL"),
                     nullable=True, index=True)
    # Legacy: no code reads it. Kept so no existing data is dropped.
    drug_list = Column(JSONB)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True))

    # NOT VALID in the database: enforced for new and changed rows only, so
    # existing rows are never rejected or rewritten.
    __table_args__ = (
        CheckConstraint(
            "upper(role) IN ('NURSE', 'JUNIOR_DOCTOR', 'SENIOR_DOCTOR', 'DOCTOR', 'ADMIN')",
            name="ck_sessions_role"),
        CheckConstraint(
            "status IS NULL OR status IN ('started', 'transcribed', 'completed')",
            name="ck_sessions_status"),
    )