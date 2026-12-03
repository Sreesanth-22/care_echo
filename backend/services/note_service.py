from datetime import date, datetime, timezone
from uuid import UUID
from sqlalchemy.orm import Session as DBSession
from models.note import Note
from models.session import Session
from services import template_service, signature_service
from sqlalchemy import func
import logging

logger = logging.getLogger(__name__)

NURSE_ROLES = ("NURSE",)
# These roles add to a note someone else already filled, instead of writing it.
SENIOR_ROLES = ("SENIOR_DOCTOR",)


def get_visit_note(db: DBSession, uhid: str, template_id: str) -> Note | None:
    return (
        db.query(Note)
        .filter(Note.uhid == uhid)
        .filter(Note.template_id == template_id)
        .filter(Note.visit_date == date.today())
        .first()
    )


def save_field_values(db: DBSession, uhid: str, template_id: str, session_id, field_values: dict) -> Note:
    note = get_visit_note(db, uhid, template_id)

    if note is None:
        note = Note(
            uhid=uhid,
            visit_date=date.today(),
            template_id=template_id,
            session_ids=[],
            field_values={},
            approvals={},
        )
        db.add(note)

    note.field_values = {**note.field_values, **field_values}

    if str(session_id) not in note.session_ids:
        note.session_ids = note.session_ids + [str(session_id)]

    db.commit()
    db.refresh(note)
    return note


def get_junior_doctor(db: DBSession, note: Note | None) -> dict | None:
    """Who took today's note, for the senior doctor's screen. The signed name
    when the junior approved; otherwise whoever recorded it (the latest junior
    session on the note), marked as not signed yet."""
    if note is None:
        return None

    signed = (note.approvals or {}).get("JUNIOR_DOCTOR")
    if signed:
        return {"name": signed["by"], "designation": signed.get("designation"),
                "signed": True, "at": signed.get("at")}

    ids = []
    for sid in note.session_ids or []:
        try:
            ids.append(UUID(sid))
        except ValueError:
            continue
    if not ids:
        return None

    session = (
        db.query(Session)
        .filter(Session.id.in_(ids))
        .filter(func.upper(Session.role) == "JUNIOR_DOCTOR")
        .order_by(Session.created_at.desc())
        .first()
    )
    if session is None:
        return None
    return {"name": session.username, "designation": None, "signed": False, "at": None}


def get_nurse_captured(db: DBSession, uhid: str, template_id: str, require_approval: bool = True) -> dict | None:
    note = get_visit_note(db, uhid, template_id)
    if note is None:
        return None

    if require_approval and not (set(note.approvals or {}) & set(NURSE_ROLES)):
        return None

    template = template_service.load_template(template_id)
    if template is None:
        return None

    items = []
    for field in template_service.iter_fields(template):
        roles = field.get("roles")
        if not roles or not any(r in NURSE_ROLES for r in roles):
            continue

        value = note.field_values.get(field["key"])
        if value in (None, "", [], {}):
            continue

        items.append({
            "key": field["key"],
            "label": field["label"],
            "type": field["type"],
            "value": value,
        })

    if not items:
        return None

    return {"approvals": note.approvals, "items": items}

def approve_note(db: DBSession, uhid: str, template_id: str, session_id,
                 role: str, username: str, field_values: dict) -> Note:
    template = template_service.load_template(template_id)
    # Senior doctor approves the final consolidated report, so all fields in the visit are accepted
    if role.upper() in ("SENIOR_DOCTOR", "DOCTOR", "ADMIN"):
        allowed = {f["key"] for f in template_service.iter_fields(template)}
    else:
        allowed = {f["key"] for f in template_service.fields_for_role(template, role)}
    accepted = {k: v for k, v in field_values.items() if k in allowed}

    dropped = set(field_values) - set(accepted)
    if dropped:
        logger.warning(f"Ignored {len(dropped)} field(s) not owned by {role}: {sorted(dropped)}")

    note = save_field_values(db, uhid, template_id, session_id, accepted)

    # str(func.now()) stringified the SQL function object, so every approval
    # recorded the literal text "now()". A signature without a time is worthless.
    signed_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    signature = signature_service.resolve(username)

    note.approvals = {
        **note.approvals,
        role.upper(): {
            "by": signature["name"],
            "clinician_id": signature.get("clinician_id"),
            "designation": signature.get("designation"),
            "at": signed_at,
            "image": signature["image_status"],   # or why there isn't one
        },
    }
    db.commit()
    db.refresh(note)
    return note