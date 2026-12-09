from typing import Any
from pydantic import BaseModel
from uuid import UUID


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

class TermPickRequest(BaseModel):
    session_id: UUID
    field: str
    span_key: str
    # The chosen term, or None with keep=True to keep the wording as said.
    # term_id None and keep False clears the pick.
    term_id: str | None = None
    keep: bool = False


class ReopenRequest(BaseModel):
    session_id: UUID
    pin: str | None = None
    reason: str = ""


class ConflictPickRequest(BaseModel):
    session_id: UUID
    key: str
    # Index of the candidate to use, or None with `value` for a typed value.
    choice: int | None = None
    value: Any = None
