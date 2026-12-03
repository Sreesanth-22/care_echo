from pydantic import BaseModel, computed_field
from typing import Optional
from datetime import datetime
from uuid import UUID
from services.note_service import NURSE_ROLES

class SessionCreate(BaseModel):
    uhid: str
    username: str
    role: str
    template_id: str
    department: Optional[str] = None
    patient_name: Optional[str] = None
    custom_field_name: Optional[str] = None
    custom_field_value: Optional[str] = None

class SessionUpdate(BaseModel):
    uhid: Optional[str] = None
    template_id: Optional[str] = None
    patient_name: Optional[str] = None

class SessionResponse(BaseModel):
    id: UUID
    uhid: str
    username: str
    role: str
    template_id: str
    department: Optional[str]
    status: str
    patient_name: Optional[str] = None
    custom_field_name: Optional[str] = None
    custom_field_value: Optional[str] = None
    audio_path: Optional[str] = None
    nurse_audio_path: Optional[str] = None
    junior_audio_path: Optional[str] = None
    transcript: Optional[list] = None
    nurse_transcript: Optional[list] = None
    junior_transcript: Optional[list] = None
    created_at: Optional[datetime] = None

    @computed_field
    @property
    def is_nurse(self) -> bool:
        return self.role.upper() in NURSE_ROLES

    @computed_field
    @property
    def has_audio(self) -> bool:
        return bool(self.audio_path)

    @computed_field
    @property
    def has_nurse_audio(self) -> bool:
        return bool(self.nurse_audio_path)

    @computed_field
    @property
    def has_junior_audio(self) -> bool:
        return bool(self.junior_audio_path)

    class Config:
        from_attributes = True
