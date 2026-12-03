import uuid
from sqlalchemy import Column, String, Date, DateTime, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID, JSONB
from database import Base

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
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("uhid", "visit_date", "template_id", name="uq_note_visit"),
    )