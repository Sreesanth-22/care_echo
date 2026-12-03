from sqlalchemy.orm import Session as DBSession
from services import template_service
from models.session import Session
from schemas.session_schemas import SessionCreate


def create_session(db: DBSession, data: SessionCreate) -> Session:
    template = template_service.load_template(data.template_id)
    if template is None:
        raise ValueError(f"Unknown template '{data.template_id}'")

    if not template_service.fields_for_role(template, data.role):
        raise ValueError(
            f"Role '{data.role}' has no fields in template '{data.template_id}'"
        )

    session = Session(
        uhid=data.uhid,
        username=data.username,
        role=data.role,
        template_id=data.template_id,
        department=data.department,
        patient_name=getattr(data, "patient_name", None),
        custom_field_name=getattr(data, "custom_field_name", None),
        custom_field_value=getattr(data, "custom_field_value", None),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


import uuid


def get_session(db: DBSession, session_id) -> Session | None:
    if not session_id or str(session_id).strip().lower() in ("null", "none", "undefined", ""):
        return None
    try:
        if isinstance(session_id, str):
            uuid_obj = uuid.UUID(session_id.strip())
        else:
            uuid_obj = session_id
        return db.query(Session).filter(Session.id == uuid_obj).first()
    except (ValueError, TypeError):
        return None


def list_sessions(db: DBSession, limit: int = 100, offset: int = 0) -> list[Session]:
    return (
        db.query(Session)
        .order_by(Session.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
