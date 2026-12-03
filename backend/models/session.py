import uuid
from sqlalchemy import Column, String, DateTime, Text, func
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
    created_at = Column(DateTime, server_default=func.now())
    completed_at = Column(DateTime)