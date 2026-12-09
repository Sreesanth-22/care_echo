import uuid
from uuid import UUID
from sqlalchemy import event, func, inspect
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session as DBSession
from models.note import Note, NoteVersion, SIGNED, AMENDED
from models.session import Session
from models.recording import Recording
from services import clock, template_service, signature_service
from config import SIGNING_ROLES
import logging

logger = logging.getLogger(__name__)

NURSE_ROLES = ("NURSE",)
# These roles add to a note someone else already filled, instead of writing it.
SENIOR_ROLES = ("SENIOR_DOCTOR",)

# What a signature covers. Once a note is signed none of these may change.
# (session_ids, source_map, ambiguities and draft_progress are bookkeeping, not
# clinical content, so linking or viewing a signed note still works.)
FROZEN_COLUMNS = ("field_values", "jr_field_values", "locked_fields", "term_picks",
                  "approvals", "uhid", "visit_date", "template_id")


class NoteLocked(Exception):
    """The note was signed and can no longer be changed. str() is a message
    for the clinician."""


class ReopenRefused(Exception):
    """The note can't be reopened. str() is a message for the clinician."""


def is_signed(note) -> bool:
    return getattr(note, "status", None) == SIGNED


def locked_message(note) -> str:
    who = ((getattr(note, "approvals", None) or {}).get("SENIOR_DOCTOR") or {}).get("by")
    when = getattr(note, "signed_at", None)
    when_text = when.astimezone(clock.HOSPITAL_TZ).strftime("%d %b %Y %H:%M") if when else None
    parts = ["This note has been signed"]
    if who:
        parts.append(f"by {who}")
    if when_text:
        parts.append(f"on {when_text}")
    return " ".join(parts) + ". Reopen it to make changes."


def ensure_editable(note) -> None:
    if is_signed(note):
        raise NoteLocked(locked_message(note))


@event.listens_for(DBSession, "before_flush")
def _refuse_changes_to_signed_notes(db, flush_context, instances):
    """Last line of defence: whatever code path tries it, a signed note's
    content is never written. Routes check first and answer 409; this catches
    anything they miss."""
    for obj in list(db.dirty):
        if not isinstance(obj, Note):
            continue
        state = inspect(obj)
        hist = state.attrs.status.history
        was = (list(hist.deleted) or list(hist.unchanged) or [None])[0]
        if was != SIGNED:
            continue
        changed = [c for c in FROZEN_COLUMNS if state.attrs[c].history.has_changes()]
        if changed:
            raise NoteLocked(locked_message(obj))
    for obj in list(db.deleted):
        if isinstance(obj, Note) and is_signed(obj):
            raise NoteLocked(locked_message(obj))


def get_visit_note(db: DBSession, uhid: str, template_id: str) -> Note | None:
    """Today's note for this patient and template.

    Only for joining a visit that has no note linked to it yet. Everything that
    already has a consultation in hand must use get_note_for_session(): "today"
    stops matching at midnight, so a date lookup lost every older note (PDFs
    404'd, a next-day edit started an empty note).
    """
    return (
        db.query(Note)
        .filter(Note.uhid == uhid)
        .filter(Note.template_id == template_id)
        .filter(Note.visit_date == clock.today())
        .order_by((Note.status == SIGNED).asc(), Note.updated_at.desc())
        .first()
    )


def get_latest_note(db: DBSession, uhid: str, template_id: str) -> Note | None:
    """The most recent note for this patient and template, on any day."""
    return (
        db.query(Note)
        .filter(Note.uhid == uhid, Note.template_id == template_id)
        .order_by(Note.visit_date.desc(), Note.updated_at.desc())
        .first()
    )


def _link(session: Session, note: Note) -> None:
    if session.note_id != note.id:
        session.note_id = note.id
    if str(session.id) not in (note.session_ids or []):
        note.session_ids = (note.session_ids or []) + [str(session.id)]


def get_note_for_session(db: DBSession, session: Session, lock: bool = False) -> Note | None:
    """The note this consultation writes to, whatever day it is now.

    In order: the note the session is linked to; a note that already lists the
    session (older rows, from before the link existed); otherwise today's note
    for the same patient and template, which the session then joins (nurse,
    junior and senior recording the same visit share one note).

    lock=True takes a row lock, so a read-merge-write cannot interleave with
    the live draft's own merge.
    """
    query = db.query(Note)
    if lock:
        query = query.with_for_update()

    note = None
    if getattr(session, "note_id", None):
        note = query.filter(Note.id == session.note_id).first()
    if note is None:
        note = (
            query.filter(Note.session_ids.contains([str(session.id)]))
            .order_by(Note.visit_date.desc())
            .first()
        )
    if note is None:
        # Join today's open note for the visit. A signed note is finished: a new
        # consultation after sign-off starts its own note.
        note = (
            query.filter(Note.uhid == session.uhid, Note.template_id == session.template_id)
            .filter(Note.visit_date == clock.today(), Note.status != SIGNED)
            .first()
        )
    if note is not None:
        _link(session, note)
    return note


def get_or_create_note_for_session(db: DBSession, session: Session, lock: bool = False) -> Note:
    note = get_note_for_session(db, session, lock=lock)
    if note is not None:
        return note
    # Nurse and junior doctor often start the same visit together. A plain
    # check-then-insert let both insert, and the second failed on the unique
    # index with a 500. ON CONFLICT DO NOTHING waits for the other insert and
    # then uses its row.
    db.execute(
        pg_insert(Note.__table__)
        .values(
            id=uuid.uuid4(), uhid=session.uhid, visit_date=clock.today(),
            template_id=session.template_id, session_ids=[], field_values={},
            jr_field_values={}, locked_fields=[], source_map={}, ambiguities={},
            approvals={}, draft_progress={}, term_picks={}, status="draft",
        )
        .on_conflict_do_nothing(
            index_elements=["uhid", "visit_date", "template_id"],
            index_where=Note.status != SIGNED,
        )
    )
    query = db.query(Note)
    if lock:
        query = query.with_for_update()
    note = (
        query.filter(Note.uhid == session.uhid, Note.template_id == session.template_id,
                     Note.visit_date == clock.today(), Note.status != SIGNED)
        .one()
    )
    _link(session, note)
    return note


def save_field_values(db: DBSession, session: Session, field_values: dict,
                      lock: bool = False, commit: bool = True) -> Note:
    """Merge field values into the session's note. With commit=False the caller
    finishes the change and commits once, so a half-done save is never seen."""
    note = get_or_create_note_for_session(db, session, lock=lock)
    ensure_editable(note)
    note.field_values = {**(note.field_values or {}), **field_values}
    if commit:
        db.commit()
        db.refresh(note)
    return note


def _newer_approval(a: dict | None, b: dict | None) -> dict | None:
    """Of two signatures for the same role, the later one."""
    if not a or not b:
        return a or b
    return a if str(a.get("at") or "") >= str(b.get("at") or "") else b


def merge_note_into(source: Note, target: Note) -> None:
    """Fold every part of `source` into `target`, keeping all of both.

    The moved consultation (`source`) wins where both set the same form field,
    as before. Nothing is dropped: signatures, edit locks, the Jr. Doctor
    snapshot, transcript links, open questions, draft progress and term picks
    all carry over. (Only field_values, term_picks and session_ids used to.)
    """
    target.field_values = {**(target.field_values or {}), **(source.field_values or {})}
    target.jr_field_values = {**(target.jr_field_values or {}), **(source.jr_field_values or {})}
    target.locked_fields = sorted(set(target.locked_fields or []) | set(source.locked_fields or []))
    target.source_map = {**(target.source_map or {}), **(source.source_map or {})}
    target.ambiguities = {**(target.ambiguities or {}), **(source.ambiguities or {})}
    target.draft_progress = {**(target.draft_progress or {}), **(source.draft_progress or {})}

    approvals = dict(target.approvals or {})
    for role, signed in (source.approvals or {}).items():
        approvals[role] = _newer_approval(approvals.get(role), signed)
    target.approvals = approvals

    picks = {k: dict(v) for k, v in (target.term_picks or {}).items()}
    for field, spans in (source.term_picks or {}).items():
        picks.setdefault(field, {}).update(spans or {})
    target.term_picks = picks

    moved = [sid for sid in (source.session_ids or []) if sid not in (target.session_ids or [])]
    target.session_ids = (target.session_ids or []) + moved


def change_uhid(db: DBSession, session: Session, new_uhid: str) -> None:
    """Move a consultation, and the note it writes to, to a corrected UHID.

    When the new UHID already has an open note for the same day and template,
    this session's note is merged into it (see merge_note_into). A signed note
    can't be moved: raises NoteLocked. Does not commit.
    """
    new_uhid = (new_uhid or "").strip()
    if not new_uhid or new_uhid == session.uhid:
        return
    note = get_note_for_session(db, session, lock=True)
    if note is not None:
        ensure_editable(note)
    session.uhid = new_uhid
    if note is None:
        return
    target = (
        db.query(Note)
        .filter(Note.uhid == new_uhid, Note.visit_date == note.visit_date,
                Note.template_id == note.template_id, Note.id != note.id,
                Note.status != SIGNED)
        .with_for_update()
        .first()
    )
    if target is None:
        note.uhid = new_uhid
        return
    merge_note_into(note, target)
    for other in db.query(Session).filter(Session.note_id == note.id).all():
        other.note_id = target.id
    # Recordings follow their visit to the merged note (the FK would otherwise
    # set them to NULL when the old note is deleted below).
    db.query(Recording).filter(Recording.note_id == note.id).update(
        {Recording.note_id: target.id}, synchronize_session=False)
    session.note_id = target.id
    logger.info(f"UHID change merged note {note.id} into {target.id}")
    db.delete(note)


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


def get_nurse_captured(db: DBSession, note: Note | None, template_id: str,
                       require_approval: bool = True) -> dict | None:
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

def approve_note(db: DBSession, session: Session, role: str, username: str,
                 field_values: dict) -> Note:
    template = template_service.load_template(session.template_id)
    # Senior doctor approves the final consolidated report, so all fields in the visit are accepted
    if role.upper() in ("SENIOR_DOCTOR", "DOCTOR", "ADMIN"):
        allowed = {f["key"] for f in template_service.iter_fields(template)}
    else:
        allowed = {f["key"] for f in template_service.fields_for_role(template, role)}
    accepted = {k: v for k, v in field_values.items() if k in allowed}

    dropped = set(field_values) - set(accepted)
    if dropped:
        logger.warning(f"Ignored {len(dropped)} field(s) not owned by {role}: {sorted(dropped)}")

    note = save_field_values(db, session, accepted, lock=True, commit=False)

    # str(func.now()) stringified the SQL function object, so every approval
    # recorded the literal text "now()". A signature without a time is worthless.
    signed_now = clock.now()
    signed_at = signed_now.isoformat(timespec="seconds")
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

    # The senior doctor's signature freezes the note and keeps a copy of exactly
    # what was signed. Nurse and junior approvals don't freeze anything.
    if role.upper() in SIGNING_ROLES:
        resigning = note.status == AMENDED
        reopen_reason = last_reopen_reason(db, note) if resigning else None
        note.status = SIGNED
        note.signed_at = signed_now
        db.flush()
        reason = REASON_SIGNED
        if resigning:
            reason = f"{REASON_RESIGNED}: {reopen_reason}" if reopen_reason else REASON_RESIGNED
        _snapshot(db, note, reason, signature["name"], role.upper())
    db.commit()
    db.refresh(note)
    return note


# NoteVersion.reason values. A reason typed by the clinician follows after ": ".
REASON_SIGNED = "signed"
REASON_REOPENED = "reopened"
REASON_RESIGNED = "re-signed"


def _snapshot(db: DBSession, note: Note, reason: str, by: str | None, role: str | None) -> NoteVersion:
    last = (db.query(func.max(NoteVersion.version_no))
            .filter(NoteVersion.note_id == note.id).scalar()) or 0
    version = NoteVersion(
        note_id=note.id, version_no=last + 1, uhid=note.uhid,
        visit_date=note.visit_date, template_id=note.template_id,
        field_values=note.field_values or {}, jr_field_values=note.jr_field_values or {},
        locked_fields=note.locked_fields or [], term_picks=note.term_picks or {},
        approvals=note.approvals or {}, signed_by=by, signed_role=role, reason=reason,
        source_map=note.source_map or {}, conflicts=note.conflicts or {}, created_by=by,
    )
    db.add(version)
    return version


def signed_versions(db: DBSession, note: Note) -> list[NoteVersion]:
    """Every signed copy of the note, oldest first (reopen records left out)."""
    rows = (db.query(NoteVersion).filter(NoteVersion.note_id == note.id)
            .order_by(NoteVersion.version_no.asc()).all())
    return [v for v in rows if (v.reason or "").split(":")[0] in (REASON_SIGNED, REASON_RESIGNED)]


def last_reopen_reason(db: DBSession, note: Note) -> str | None:
    """The reason given at the latest reopen, if the note was reopened after its
    latest signing. Checkpoint copies (take finished, conflict picked) between
    them are skipped."""
    rows = (db.query(NoteVersion).filter(NoteVersion.note_id == note.id)
            .order_by(NoteVersion.version_no.desc()).all())
    for row in rows:
        kind = (row.reason or "").split(":")[0]
        if kind in (REASON_SIGNED, REASON_RESIGNED):
            return None
        if kind == REASON_REOPENED:
            return (row.reason.split(":", 1)[1].strip() if ":" in row.reason else "") or None
    return None


# Checkpoint copies (not signatures).
REASON_TAKE_FINISHED = "take finished"
REASON_CONFLICT_PICKED = "conflict picked"


def snapshot_finished_takes(db: DBSession, note: Note, bounds: list, upto: int, role: str,
                            by: str | None) -> bool:
    """A note version for each finished take the draft has now read to its end
    (once per take). Returns True if any was added; the caller commits."""
    made = False
    for b in bounds:
        if b.get("status") != "finished" or b["end"] > upto or b["end"] <= b["start"]:
            continue
        rec_id = UUID(str(b["recording_id"]))
        exists = (db.query(NoteVersion.id)
                  .filter(NoteVersion.note_id == note.id, NoteVersion.recording_id == rec_id)
                  .first())
        if exists:
            continue
        version = _snapshot(db, note, f"{REASON_TAKE_FINISHED}: {role} take {b['take_no']}",
                            by, (role or "").upper())
        version.recording_id = rec_id
        made = True
    return made


class ConflictRefused(Exception):
    """str() is a message for the clinician."""


def pick_conflict(db: DBSession, session: Session, ckey: str, choice: int | None, typed,
                  username: str | None) -> Note:
    """A clinician picks one value (or types another) for a conflict. The field
    is then locked so the AI leaves it alone, and a note version is kept."""
    from services import consolidation_service
    import copy
    note = get_note_for_session(db, session, lock=True)
    if note is None:
        raise ConflictRefused("No note for this consultation yet.")
    ensure_editable(note)
    conflicts = copy.deepcopy(note.conflicts or {})
    if ckey.startswith("_") or ckey not in conflicts:
        raise ConflictRefused("This conflict no longer exists. Reload the note.")
    if choice is None and (typed is None or (isinstance(typed, str) and not typed.strip())):
        raise ConflictRefused("Pick one of the values or type a value.")
    try:
        values, field = consolidation_service.resolve(note.field_values or {}, conflicts, ckey,
                                                      choice, typed, username)
    except ValueError as e:
        raise ConflictRefused(str(e))
    note.field_values = values
    note.conflicts = conflicts
    note.locked_fields = sorted(set(note.locked_fields or []) | {field})
    db.flush()
    _snapshot(db, note, f"{REASON_CONFLICT_PICKED}: {ckey}", username, (session.role or "").upper())
    return note


def reopen_note(db: DBSession, session: Session, username: str, reason: str) -> Note:
    """Open a signed note for changes (re-sign, for UAT).

    The signed copy stays in note_versions untouched, and a record of who
    reopened it and why is added there. The note becomes "amended", which edits,
    recording and the AI draft treat like a draft, until it is signed again.
    Does not commit.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ReopenRefused("Give a reason for reopening the signed note.")
    note = get_note_for_session(db, session, lock=True)
    if note is None:
        raise ReopenRefused("This consultation has no note yet.")
    if not is_signed(note):
        raise ReopenRefused("This note is not signed, so it is already open for changes.")
    # Only one open note per patient, form and day: a visit started after the
    # sign-off already holds that place.
    other = (
        db.query(Note.id)
        .filter(Note.uhid == note.uhid, Note.visit_date == note.visit_date,
                Note.template_id == note.template_id, Note.id != note.id,
                Note.status != SIGNED)
        .first()
    )
    if other is not None:
        raise ReopenRefused(
            "This patient already has another open note for this form today. "
            "Finish or sign that one before reopening this note.")
    note.status = AMENDED
    db.flush()
    _snapshot(db, note, f"{REASON_REOPENED}: {reason}", username, (session.role or "").upper())
    return note
