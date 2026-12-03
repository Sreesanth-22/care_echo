from pydantic import BaseModel
from uuid import UUID


class GenerateRequest(BaseModel):
    session_id: UUID
    role: str | None = None
    # Senior doctor only. The form as it is on screen (the junior's capture plus
    # any hand edits), and how many transcript lines earlier Generates already
    # consumed. Ignored for the other roles.
    field_values: dict | None = None
    since: int = 0
    # A transcript the user pasted instead of recording. When present it is the
    # only transcript: it replaces what the session holds and nothing else is
    # read, so speech-to-text is skipped entirely. Any role.
    transcript_text: str | None = None

class SaveDraftRequest(BaseModel):
    session_id: UUID
    field_values: dict
    uhid: str | None = None
    role: str | None = None
    edited_fields: list[str] | None = None
    locked_fields: list[str] | None = None
    revert_field: str | None = None
    junior_normalized_note: str | None = None
    senior_normalized_note: str | None = None
    nurse_transcript: str | None = None
    junior_transcript: str | None = None
    senior_transcript: str | None = None
    nurse_english_translation: str | None = None
    junior_english_translation: str | None = None
    senior_english_translation: str | None = None


class ContinuousDraftRequest(BaseModel):
    session_id: UUID
    role: str = "senior_doctor"
    transcript_lines: list[dict] | None = None


class MapSourcesRequest(BaseModel):
    session_id: UUID

class ApproveRequest(BaseModel):
    session_id: UUID
    field_values: dict
    uhid: str | None = None
    # Only the signing role sends one; absent for nurse and junior doctor.
    pin: str | None = None

class GenerateNormalizedNoteRequest(BaseModel):
    session_id: UUID
    role: str
    transcript_text: str | None = None

class PopulateFormDataRequest(BaseModel):
    session_id: UUID
    senior_note: str
    junior_note: str | None = None
    current_values: dict | None = None