from types import SimpleNamespace
from datetime import datetime, timezone
import logging
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func
from sqlalchemy.orm import Session as DBSession
from config import APPROVAL_PIN, SIGNING_ROLES
from database import get_db
from schemas.note_schemas import (
    ApproveRequest,
    ConflictPickRequest,
    ReopenRequest,
    TermPickRequest,
    ContinuousDraftRequest,
    MapSourcesRequest,
    SaveDraftRequest,
)
from services import (
    consolidation_service,
    continuous_draft_service,
    correction_service,
    note_service,
    template_service,
    pdf_service,
    transcript_service,
    review_report_service,
    term_service,
    clock,
)
from services.session_service import get_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/notes")



def _doctor_approved(note) -> bool:
    """A note counts as done when someone other than the nurse has signed it."""
    roles = set(note.approvals or {})
    return bool(roles - set(note_service.NURSE_ROLES))


def _note_for(db: DBSession, uhid: str, template_id: str, session_id: str | None):
    """The note a request means: the consultation's own note when a session is
    given, otherwise the patient's latest note for the template (any day)."""
    if session_id:
        session = get_session(db, session_id)
        if session is not None:
            note = note_service.get_note_for_session(db, session)
            if note is not None:
                return note
    return note_service.get_latest_note(db, uhid, template_id)


def _term_chips(note, template) -> dict:
    """Neurology term chips for the note's free-text fields (correction layer)."""
    if note is None or not template:
        return {}
    try:
        return term_service.chips_for_values(note.field_values or {}, template, note.term_picks or {})
    except Exception as e:   # the form must still load if the term list is broken
        logger.error(f"Term matching failed: {type(e).__name__}: {e}")
        return {}


@router.get("/status")
def note_status(uhid: str, template_id: str, session_id: str | None = None,
                db: DBSession = Depends(get_db)):
    """Does this consultation have a note, and has a doctor approved it?
    Drives the dashboard's per-consultation badges."""
    note = _note_for(db, uhid, template_id, session_id)
    if note is None:
        return {"exists": False, "approved": False, "nurse_done": False}

    roles = set(note.approvals or {})
    return {
        "exists": True,
        "approved": _doctor_approved(note),
        "nurse_done": bool(roles & set(note_service.NURSE_ROLES)),
    }


@router.get("/current")
def current_note(
    uhid: str,
    template_id: str,
    session_id: str | None = None,
    db: DBSession = Depends(get_db),
):
    """Return the consultation's note (or the patient's latest for the template),
    including Jr/Sr diffs, locks, provenance, and ambiguities."""
    note = _note_for(db, uhid, template_id, session_id)
    if session_id and note is not None:
        db.commit()            # keep the session -> note link found for older rows

    template = template_service.load_template(template_id)
    diffs = (
        continuous_draft_service.compute_jr_sr_diffs(template, note.jr_field_values, note.field_values)
        if note and template
        else {}
    )
    return {
        "exists": note is not None,
        "note_id": str(note.id) if note else None,
        "field_values": note.field_values if note else {},
        "jr_field_values": (note.jr_field_values or {}) if note else {},
        "locked_fields": (note.locked_fields or []) if note else [],
        "source_map": (note.source_map or {}) if note else {},
        "ambiguities": (note.ambiguities or {}) if note else {},
        "conflicts": (note.conflicts or {}) if note else {},
        "diffs": diffs,
        "approvals": (note.approvals or {}) if note else {},
        "status": note.status if note else None,
        "signed_at": note.signed_at.isoformat() if note and note.signed_at else None,
        "signed_versions": len(note_service.signed_versions(db, note)) if note else 0,
        "junior_doctor": note_service.get_junior_doctor(db, note),
        "term_chips": _term_chips(note, template),
        "draft_unread": _draft_unread(db, session_id, note),
    }


def _draft_unread(db: DBSession, session_id: str | None, note) -> dict:
    """Transcript lines per role not yet read into this visit's form ({} when done)."""
    if not session_id or note is None:
        return {}
    session = get_session(db, session_id)
    return continuous_draft_service.unread_counts(session, note) if session is not None else {}


@router.get("/formulary/search")
def search_formulary(q: str = "", limit: int = 8, db: DBSession = Depends(get_db)):
    """Search hospital formulary_drugs for dropdown / manual drug selection."""
    return {"results": correction_service.search_formulary(db, q, limit=limit)}


@router.post("/continuous-draft")
async def continuous_draft(payload: ContinuousDraftRequest, db: DBSession = Depends(get_db)):
    """Incrementally update draft note from background English transcripts + drug correction."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        result = await continuous_draft_service.generate_continuous_draft(
            db=db,
            session=session,
            role=payload.role,
            transcript_lines=payload.transcript_lines,
        )
        note = note_service.get_note_for_session(db, session)
        result["term_chips"] = _term_chips(note, template_service.load_template(session.template_id))
        result["draft_unread"] = continuous_draft_service.unread_counts(session, note)
        return result
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    except note_service.NoteLocked as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    except RuntimeError as e:
        # The model's reply could not be read (e.g. cut off at max_tokens). Say so
        # instead of a bare 500, and release the row lock taken during the merge.
        db.rollback()
        raise HTTPException(status_code=502, detail=str(e))


@router.post("/map-sources")
async def map_note_sources(payload: MapSourcesRequest, db: DBSession = Depends(get_db)):
    """Generate transcription-to-note-field provenance mapping for an already-saved consultation."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        return await continuous_draft_service.map_sources_for_saved_note(db=db, session=session)
    except note_service.NoteLocked as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))


@router.get("/pdf")
def note_pdf(uhid: str, template_id: str, name: str | None = None,
             age: str | None = None, sex: str | None = None,
             session_id: str | None = None,
             db: DBSession = Depends(get_db)):
    note = _note_for(db, uhid, template_id, session_id)
    if note is None:
        raise HTTPException(status_code=404, detail="No note for this consultation")

    template = template_service.load_template(template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Template not found")

    # A note reopened for changes prints what was last signed, not the edits in
    # progress under the old signature. A note signed more than once is marked
    # as amended.
    signed = note_service.signed_versions(db, note)
    source = note
    if note.status == note_service.AMENDED and signed:
        last = signed[-1]
        source = SimpleNamespace(uhid=last.uhid, visit_date=last.visit_date,
                                 created_at=note.created_at, field_values=last.field_values,
                                 approvals=last.approvals)
    amended_on = None
    if len(signed) > 1:
        stamp = signed[-1].created_at
        amended_on = stamp.astimezone(clock.HOSPITAL_TZ).strftime("%d %b %Y") if stamp else ""

    pdf = pdf_service.build_note_pdf(template, source, patient_name=name,
                                     patient_age=age, patient_sex=sex, amended_on=amended_on)
    filename = f"{uhid}_{template_id}_{note.visit_date}.pdf"

    # inline: the browser opens it in a tab, and the doctor can still save it.
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/nurse-captured")
def nurse_captured(uhid: str, template_id: str, session_id: str | None = None,
                   db: DBSession = Depends(get_db)):
    session = get_session(db, session_id) if session_id else None
    note = (note_service.get_note_for_session(db, session) if session
            else note_service.get_visit_note(db, uhid, template_id))
    context = note_service.get_nurse_captured(db, note, template_id, require_approval=False)

    if context is None:
        return {"captured": False, "approved": False,"items": []}

    approved = bool(set(context["approvals"] or {}) & set(note_service.NURSE_ROLES))

    return {
        "captured": True,
        "approved": approved,
        "items": context["items"],
    }


@router.get("/upcoming-reviews")
def upcoming_reviews(limit: int = 100, db: DBSession = Depends(get_db)):
    """FR-105 Upcoming Review Report powered by structured review_date and advised tests."""
    return {"reviews": review_report_service.build_upcoming_reviews_report(db, limit=limit)}


@router.post("/draft")
def save_draft(payload: SaveDraftRequest, db: DBSession = Depends(get_db)):
    try:
        return _save_draft(payload, db)
    except note_service.NoteLocked as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))


def _save_draft(payload: SaveDraftRequest, db: DBSession):
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    target_uhid = payload.uhid.strip() if payload.uhid and payload.uhid.strip() else session.uhid
    if not target_uhid or not target_uhid.strip():
        raise HTTPException(status_code=400, detail="UHID is strictly required to save a draft.")
    note_service.change_uhid(db, session, target_uhid)

    fields_to_save = dict(payload.field_values)
    existing_notes = dict(fields_to_save.get("__normalized_notes__") or {})
    if payload.junior_normalized_note is not None:
        existing_notes["junior"] = payload.junior_normalized_note
    if payload.senior_normalized_note is not None:
        existing_notes["senior"] = payload.senior_normalized_note
    if existing_notes:
        fields_to_save["__normalized_notes__"] = existing_notes

    # Persist any manually typed/edited transcripts and English translations to session if provided
    for text, english, role in (
        (payload.nurse_transcript, payload.nurse_english_translation, "nurse"),
        (payload.junior_transcript, payload.junior_english_translation, "junior_doctor"),
        (payload.senior_transcript, payload.senior_english_translation, "senior_doctor"),
    ):
        if text and text.strip():
            lines = transcript_service.lines_from_pair(text.strip(), english)
            transcript_service.save_transcript(db, session.id, lines, role=role, commit=False)

    # One transaction, under a row lock: the edited values and the lock that
    # protects them land together. (They were two commits, and a live draft
    # merging in between could overwrite an edit that was saved but not yet
    # locked.)
    note = note_service.save_field_values(db, session, fields_to_save, lock=True, commit=False)

    # Persist manual-edit locks, Jr. Doctor snapshot, and optional revert
    template = template_service.load_template(session.template_id)
    locked = set(note.locked_fields or [])
    if payload.locked_fields is not None:
        locked = set(payload.locked_fields)
    if payload.edited_fields:
        locked.update(payload.edited_fields)

    jr_vals = dict(note.jr_field_values or {})
    curr_vals = dict(note.field_values or {})
    norm_role = (payload.role or session.role or "").lower()

    if payload.revert_field and payload.revert_field in jr_vals:
        curr_vals[payload.revert_field] = jr_vals[payload.revert_field]
        note.field_values = curr_vals
    elif norm_role in ("junior", "junior_doctor") and template:
        doc_keys = continuous_draft_service._doctor_field_keys(template)
        for k in doc_keys:
            if k in curr_vals:
                jr_vals[k] = curr_vals[k]
        note.jr_field_values = jr_vals
    elif norm_role in ("senior", "senior_doctor") and not jr_vals and template:
        doc_keys = continuous_draft_service._doctor_field_keys(template)
        note.jr_field_values = {k: curr_vals[k] for k in doc_keys if k in curr_vals}

    note.locked_fields = sorted(locked)

    # Editing a field with different versions settles it: what was typed is the choice.
    if payload.edited_fields and note.conflicts:
        import copy
        conflicts = copy.deepcopy(note.conflicts)
        changed = False
        for k in payload.edited_fields:
            changed |= consolidation_service.resolve_by_edit(conflicts, k, note.field_values or {},
                                                             session.username)
        if changed:
            note.conflicts = conflicts
    db.commit()
    db.refresh(note)

    diffs = (
        continuous_draft_service.compute_jr_sr_diffs(template, note.jr_field_values, note.field_values)
        if template
        else {}
    )
    return {
        "status": "ok",
        "note_id": str(note.id),
        "field_values": note.field_values,
        "jr_field_values": note.jr_field_values or {},
        "locked_fields": note.locked_fields or [],
        "source_map": note.source_map or {},
        "ambiguities": note.ambiguities or {},
        "conflicts": note.conflicts or {},
        "diffs": diffs,
        "term_chips": _term_chips(note, template),
    }


@router.post("/conflict-pick")
def pick_conflict(payload: ConflictPickRequest, db: DBSession = Depends(get_db)):
    """A clinician picks which recording's value to keep (or types another)."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    try:
        note = note_service.pick_conflict(db, session, payload.key, payload.choice, payload.value,
                                          session.username)
    except note_service.NoteLocked as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    except note_service.ConflictRefused as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    db.refresh(note)
    template = template_service.load_template(session.template_id)
    return {
        "note_id": str(note.id),
        "field_values": note.field_values,
        "locked_fields": note.locked_fields or [],
        "conflicts": note.conflicts or {},
        "diffs": (continuous_draft_service.compute_jr_sr_diffs(template, note.jr_field_values,
                                                               note.field_values) if template else {}),
        "term_chips": _term_chips(note, template),
    }


@router.post("/term-pick")
def pick_term(payload: TermPickRequest, db: DBSession = Depends(get_db)):
    """Record what a clinician chose for an unclear term on this visit's note."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if payload.field not in term_service.TERM_FIELDS:
        raise HTTPException(status_code=400, detail="This field has no term matching")
    department = term_service.department_of(template_service.load_template(session.template_id))
    if payload.term_id and payload.term_id not in term_service.term_ids(department):
        raise HTTPException(status_code=400, detail="Unknown term")
    note = note_service.get_note_for_session(db, session, lock=True)
    if note is None:
        raise HTTPException(status_code=404, detail="No note for this consultation yet")
    if note_service.is_signed(note):
        db.rollback()
        raise HTTPException(status_code=409, detail=note_service.locked_message(note))

    picks = {k: dict(v) for k, v in (note.term_picks or {}).items()}
    field_picks = picks.setdefault(payload.field, {})
    if payload.term_id or payload.keep:
        field_picks[payload.span_key] = {
            "term_id": payload.term_id if not payload.keep else None,
            "keep": bool(payload.keep),
            "by": session.username,
            "role": session.role,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
    else:
        field_picks.pop(payload.span_key, None)
    note.term_picks = picks
    db.commit()
    db.refresh(note)
    template = template_service.load_template(session.template_id)
    return {"term_picks": note.term_picks, "term_chips": _term_chips(note, template)}


@router.post("/reopen")
def reopen(payload: ReopenRequest, db: DBSession = Depends(get_db)):
    """Reopen a signed note so it can be changed and signed again (re-sign).
    Needs the signing PIN and a reason; the signed copy is kept."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if payload.pin != APPROVAL_PIN:
        logger.warning(f"Rejected reopen for {session.username}: wrong or missing PIN")
        raise HTTPException(status_code=403, detail="Incorrect PIN")
    try:
        note = note_service.reopen_note(db, session, session.username, payload.reason)
    except note_service.ReopenRefused as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    db.refresh(note)
    logger.info(f"Note {note.id} reopened by {session.username}: {payload.reason.strip()}")
    return {"note_id": str(note.id), "status": note.status,
            "signed_versions": len(note_service.signed_versions(db, note))}


@router.post("/approve")
def approve(payload: ApproveRequest, db: DBSession = Depends(get_db)):
    try:
        return _approve(payload, db)
    except note_service.NoteLocked as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))


def _approve(payload: ApproveRequest, db: DBSession):
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Signing needs the PIN. Checked before anything changes: a request with
    # the wrong PIN used to move the note to the new UHID first.
    if session.role.upper() in SIGNING_ROLES and payload.pin != APPROVAL_PIN:
        logger.warning(f"Rejected approval for {session.username}: wrong or missing PIN")
        raise HTTPException(status_code=403, detail="Incorrect PIN")

    # Every unclear term must be picked or kept before the senior doctor signs.
    if session.role.upper() in SIGNING_ROLES:
        template = template_service.load_template(session.template_id)
        current = note_service.get_note_for_session(db, session)
        values = {**((current.field_values or {}) if current else {}), **(payload.field_values or {})}
        open_terms = term_service.unresolved(
            term_service.chips_for_values(values, template, (current.term_picks or {}) if current else {}))
        if open_terms:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Resolve {len(open_terms)} unclear term(s) before signing: "
                       + ", ".join(f"“{c['span']}”" for _, c in open_terms[:5]),
            )
        # Two recordings gave different values: a clinician picks before signing.
        open_c = consolidation_service.open_conflicts((current.conflicts or {}) if current else {})
        if open_c:
            labels = {f["key"]: f.get("label", f["key"]) for f in template_service.iter_fields(template)}
            names = [labels.get(c.get("field"), c.get("field")) + (f" ({c['row']})" if c.get("row") else "")
                     for c in open_c.values()]
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Pick a value for {len(open_c)} field(s) that recordings disagree on before signing: "
                       + ", ".join(names[:5]),
            )

    target_uhid = payload.uhid.strip() if payload.uhid and payload.uhid.strip() else session.uhid
    note_service.change_uhid(db, session, target_uhid)

    note = note_service.approve_note(
        db=db,
        session=session,
        role=session.role,
        username=session.username,
        field_values=payload.field_values,
    )

    session.status = "completed"
    session.completed_at = func.now()
    db.commit()

    logger.info(f"Note {note.id} approved by {session.username} ({session.role})")

    return {
        "note_id": str(note.id),
        "field_values": note.field_values,
        "approvals": note.approvals,
        "status": note.status,
        "signed_at": note.signed_at.isoformat() if note.signed_at else None,
        "signed_versions": len(note_service.signed_versions(db, note)),
    }
