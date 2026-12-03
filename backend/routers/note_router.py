import json
import logging
import asyncio
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import func
from sqlalchemy.orm import Session as DBSession
from config import APPROVAL_PIN, SIGNING_ROLES
from database import get_db, SessionLocal
from schemas.note_schemas import (
    ApproveRequest,
    ContinuousDraftRequest,
    GenerateRequest,
    MapSourcesRequest,
    SaveDraftRequest,
    GenerateNormalizedNoteRequest,
    PopulateFormDataRequest,
)
from services import (
    continuous_draft_service,
    correction_service,
    note_service,
    template_service,
    prompt_builder,
    llm_service,
    response_parser,
    vocab_service,
    pdf_service,
    transcript_service,
    speaker_service,
    verification_service,
    review_report_service,
)
from services.session_service import get_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/notes")

STEP_LABELS = {
    "transcript": "Checking transcript",
    "prompt": "Building the prompt",
    "llm": "Asking the LLM",
    "parse": "Reading the response",
    "vocab": "Checking drug names",
    "save": "Saving note",
}


def _event(step: str, status: str, **extra) -> str:
    """One line of newline-delimited JSON — the frontend reads one event per line."""
    return json.dumps({"step": step, "label": STEP_LABELS[step], "status": status, **extra}) + "\n"


def _doctor_approved(note) -> bool:
    """A note counts as done when someone other than the nurse has signed it."""
    roles = set(note.approvals or {})
    return bool(roles - set(note_service.NURSE_ROLES))


@router.get("/status")
def note_status(uhid: str, template_id: str, db: DBSession = Depends(get_db)):
    """Does today's visit already have a note, and has a doctor approved it?
    Drives the launcher's per-patient badges."""
    note = note_service.get_visit_note(db, uhid, template_id)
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
    """Return the note for this visit/session (falls back to latest note for uhid+template
    if the consultation was created on an earlier date), including Jr/Sr diffs, locks,
    provenance, and ambiguities."""
    from models.note import Note

    note = note_service.get_visit_note(db, uhid, template_id)
    if note is None and session_id:
        candidates = (
            db.query(Note)
            .filter(Note.uhid == uhid, Note.template_id == template_id)
            .order_by(Note.visit_date.desc())
            .all()
        )
        note = next((n for n in candidates if session_id in (n.session_ids or [])), candidates[0] if candidates else None)
    elif note is None:
        note = (
            db.query(Note)
            .filter(Note.uhid == uhid, Note.template_id == template_id)
            .order_by(Note.visit_date.desc())
            .first()
        )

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
        "diffs": diffs,
        "approvals": (note.approvals or {}) if note else {},
        "junior_doctor": note_service.get_junior_doctor(db, note),
    }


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
        return await continuous_draft_service.generate_continuous_draft(
            db=db,
            session=session,
            role=payload.role,
            transcript_lines=payload.transcript_lines,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/map-sources")
async def map_note_sources(payload: MapSourcesRequest, db: DBSession = Depends(get_db)):
    """Generate transcription-to-note-field provenance mapping for an already-saved consultation."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return await continuous_draft_service.map_sources_for_saved_note(db=db, session=session)


@router.get("/pdf")
def note_pdf(uhid: str, template_id: str, name: str | None = None,
             age: str | None = None, sex: str | None = None,
             db: DBSession = Depends(get_db)):
    note = note_service.get_visit_note(db, uhid, template_id)
    if note is None:
        raise HTTPException(status_code=404, detail="No note for this visit")

    template = template_service.load_template(template_id)
    if template is None:
        raise HTTPException(status_code=404, detail="Template not found")

    pdf = pdf_service.build_note_pdf(template, note, patient_name=name,
                                     patient_age=age, patient_sex=sex)
    filename = f"{uhid}_{template_id}_{note.visit_date}.pdf"

    # inline: the browser opens it in a tab, and the doctor can still save it.
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.get("/nurse-captured")
def nurse_captured(uhid: str, template_id: str, db: DBSession = Depends(get_db)):
    context = note_service.get_nurse_captured(db, uhid, template_id, require_approval=False)

    if context is None:
        return {"captured": False, "approved": False,"items": []}

    approved = bool(set(context["approvals"] or {}) & set(note_service.NURSE_ROLES))

    return {
        "captured": True,
        "approved": approved,
        "items": context["items"],
    }


async def _generate_stream(session_id, template: dict, current_values: dict | None = None, since: int = 0,
                           pasted_text: str | None = None, role: str | None = None):
    """The real work, reported one step at a time. Runs after validation has
    already passed, so every failure from here on is an in-stream error event
    rather than an HTTP status — the response has already started with 200.

    Opens its own DB session rather than reusing the one FastAPI injected into
    generate() — that one gets closed the instant generate() returns, which
    happens before this generator has even started (see note above generate()).
    """
    db = SessionLocal()
    try:
        session = get_session(db, session_id)

        yield _event("transcript", "start")
        pasted = bool(pasted_text and pasted_text.strip())

        # In batch mode (or when pasted), the transcript is already saved
        # before note generation is triggered, so there is no streaming tail to wait for.

        target_role = (role or session.role).upper()
        is_senior = target_role in note_service.SENIOR_ROLES
        if pasted:
            # The pasted text is the one transcript: it replaces whatever the
            # session held (recorded lines included) and is read whole, so the
            # senior's `since` offset does not apply. The count it reports is
            # the new baseline for a recording made afterwards.
            transcript_lines = transcript_service.lines_from_text(pasted_text)
            transcript_service.save_transcript(db, session_id, transcript_lines, role=target_role)
            lines_total = len(transcript_lines)
            logger.info(f"Generate from pasted transcript: {lines_total} lines ({target_role})")
        else:
            if target_role == "NURSE":
                transcript_lines = session.nurse_transcript or []
            elif target_role in ("JUNIOR_DOCTOR", "JUNIOR"):
                transcript_lines = session.junior_transcript or []
            else:
                transcript_lines = session.transcript or []
            lines_total = len(transcript_lines)
        # A senior's earlier recordings are already in the form they sent, so only
        # the lines added since the last Generate go to the model.
        if is_senior and not pasted:
            transcript_lines = transcript_lines[max(since, 0):]
            logger.info(
                f"Senior generate: transcript has {lines_total} lines, since={since}, "
                f"sending {len(transcript_lines)}"
            )

        lines = []
        for line in transcript_lines:
            original = (line.get("original") or "").strip()
            translated = (line.get("translated") or "").strip()
            if not original and not translated:
                continue
            # Both halves only when they actually differ. An English-spoken line
            # comes back with the translation identical to the source, and
            # sending it twice doubles the transcript for no information —
            # straight into the token-per-minute limit.
            both = original and translated and original.casefold() != translated.casefold()
            lines.append(f"{original} | {translated}" if both else (original or translated))

        transcript_text = "\n".join(lines)

        if not transcript_text.strip():
            yield _event("transcript", "error", message="Transcript is empty")
            return
        yield _event("transcript", "done")

        nurse_context = None
        if target_role not in note_service.NURSE_ROLES:
            nurse_context = note_service.get_nurse_captured(db, session.uhid, session.template_id)

        yield _event("prompt", "start")
        if is_senior:
            prompt = prompt_builder.build_senior_prompt(
                template=template,
                transcript_text=transcript_text,
                role=target_role,
                current_values=current_values or {},
                nurse_context=nurse_context,
            )
        else:
            prompt = prompt_builder.build_prompt(
                template=template,
                transcript_text=transcript_text,
                role=target_role,
                nurse_context=nurse_context,
            )
        yield _event("prompt", "done")

        yield _event("llm", "start")
        try:
            raw = await llm_service.generate(prompt.system, prompt.user)
        except RuntimeError as e:
            yield _event("llm", "error", message=str(e))
            return
        yield _event("llm", "done")

        yield _event("parse", "start")
        if is_senior:
            field_values = response_parser.parse_updates(raw, template, target_role)
        else:
            field_values = response_parser.parse(raw, template, target_role)
        yield _event("parse", "done")

        yield _event("vocab", "start")
        field_values, vocab_changes, vocab_flags = vocab_service.correct(
            field_values=field_values,
            template=template,
            role=target_role,
            db=db,
            doctor_name=session.username,
        )
        yield _event("vocab", "done")

        logger.info(f"Parsed {len(field_values)} fields for role {target_role}"
                    + (f": {list(field_values)}" if is_senior else ""))

        yield _event("save", "start")
        note = note_service.save_field_values(
            db=db,
            uhid=session.uhid,
            template_id=session.template_id,
            session_id=session.id,
            field_values=field_values,
        )
        result = {
            "note_id": str(note.id),
            "field_values": note.field_values,
            "vocab_changes": vocab_changes,
            "vocab_flags": vocab_flags,
        }
        if is_senior:
            # The client applies just these onto its own form, which may hold
            # hand edits the database has not seen.
            result["updated"] = field_values
            result["updated_keys"] = list(field_values)
            # The client sends this back as `since`. The server's count, not the
            # browser's: tail lines saved after the socket closes never reach it.
            result["transcript_lines_used"] = lines_total
        # The lines this generate read, for the Transcript tab, whatever the role.
        # From the server because it also holds the tail lines the browser never
        # receives.
        result["transcript_used"] = transcript_lines
        yield _event("save", "done", result=result)
    finally:
        db.close()


@router.post("/generate")
async def generate(payload: GenerateRequest, db: DBSession = Depends(get_db)):
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    template = template_service.load_template(session.template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    target_role = (payload.role or session.role).upper()
    if not template_service.fields_for_role(template, target_role):
        raise HTTPException(
            status_code=400,
            detail=f"Template '{session.template_id}' has no fields for role '{target_role}'",
        )

    return StreamingResponse(
        _generate_stream(payload.session_id, template, payload.field_values, payload.since,
                         payload.transcript_text, role=target_role),
        media_type="application/x-ndjson",
    )

@router.post("/generate-normalized")
async def generate_normalized_note(payload: GenerateNormalizedNoteRequest, db: DBSession = Depends(get_db)):
    """Stage 1 of decoupled pipeline: converts speech transcript directly into structured medical summary.
    Saves ~65% token consumption by bypassing template field schemas."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    target_role = (payload.role or "DOCTOR").upper()
    transcript_text = (payload.transcript_text or "").strip()

    if not transcript_text:
        # Pull from session transcript according to role
        if target_role == "NURSE":
            lines = session.nurse_transcript or []
        elif target_role in ("JUNIOR_DOCTOR", "JUNIOR"):
            lines = session.junior_transcript or []
        else:
            lines = session.transcript or []

        transcript_text = speaker_service.format_diarized_transcript(lines)

    if not transcript_text.strip():
        raise HTTPException(status_code=400, detail="Transcript is empty")

    prompt = prompt_builder.build_normalized_note_prompt(transcript_text, doctor_role=target_role)

    try:
        raw = await llm_service.generate(prompt.system, prompt.user)
        parsed = json.loads(raw)
        normalized_text = parsed.get("normalized_note") or raw
    except Exception as e:
        logger.error(f"Generate normalized note failed: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate normalized note: {str(e)}")

    # Persist the generated normalized note in the visit note record
    try:
        note = note_service.get_visit_note(db, session.uhid, session.template_id)
        if not note:
            note = note_service.save_field_values(
                db=db,
                uhid=session.uhid,
                template_id=session.template_id,
                session_id=session.id,
                field_values={},
            )
        existing_notes = dict(note.field_values.get("__normalized_notes__") or {})
        if target_role in ("JUNIOR_DOCTOR", "JUNIOR"):
            existing_notes["junior"] = normalized_text
        else:
            existing_notes["senior"] = normalized_text
        note.field_values = {**note.field_values, "__normalized_notes__": existing_notes}
        db.commit()
    except Exception as err:
        logger.warning(f"Could not persist normalized note in visit record: {err}")

    return {
        "status": "ok",
        "role": target_role,
        "normalized_note": normalized_text,
    }


@router.post("/populate-form-data")
async def populate_form_data(payload: PopulateFormDataRequest, db: DBSession = Depends(get_db)):
    """Stage 2 of decoupled pipeline: maps Nurse vitals + Jr Note + Sr Note into template EHR fields.
    Enforces Senior consultant overrides on any conflicts."""
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    template = template_service.load_template(session.template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")

    nurse_context = note_service.get_nurse_captured(db, session.uhid, session.template_id, require_approval=False)

    prompt = prompt_builder.build_form_data_prompt(
        template=template,
        senior_note=payload.senior_note,
        junior_note=payload.junior_note,
        nurse_context=nurse_context,
        current_values=payload.current_values,
    )

    try:
        raw = await llm_service.generate(prompt.system, prompt.user)
        field_values = response_parser.parse(raw, template, "SENIOR_DOCTOR")
    except Exception as e:
        logger.error(f"Populate form data failed: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to populate form fields: {str(e)}")

    # Vocab drug name correction
    field_values, vocab_changes, vocab_flags = vocab_service.correct(
        field_values=field_values,
        template=template,
        role="SENIOR_DOCTOR",
        db=db,
        doctor_name=session.username,
    )

    # Post-fill Mentioned-but-Missing verification
    source_notes = "\n".join(p for p in (payload.junior_note, payload.senior_note) if p)
    verification_warnings = verification_service.verify_populated_fields(source_notes, field_values)

    # Save to visit note
    note = note_service.save_field_values(
        db=db,
        uhid=session.uhid,
        template_id=session.template_id,
        session_id=session.id,
        field_values=field_values,
    )

    return {
        "status": "ok",
        "note_id": str(note.id),
        "field_values": note.field_values,
        "vocab_changes": vocab_changes,
        "vocab_flags": vocab_flags,
        "verification_warnings": verification_warnings,
    }


@router.get("/upcoming-reviews")
def upcoming_reviews(limit: int = 100, db: DBSession = Depends(get_db)):
    """FR-105 Upcoming Review Report powered by structured review_date and advised tests."""
    return {"reviews": review_report_service.build_upcoming_reviews_report(db, limit=limit)}


@router.post("/draft")
def save_draft(payload: SaveDraftRequest, db: DBSession = Depends(get_db)):
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    target_uhid = payload.uhid.strip() if payload.uhid and payload.uhid.strip() else session.uhid
    if not target_uhid or not target_uhid.strip():
        raise HTTPException(status_code=400, detail="UHID is strictly required to save a draft.")

    if target_uhid != session.uhid:
        old_uhid = session.uhid
        session.uhid = target_uhid
        from models.note import Note
        notes = db.query(Note).filter(Note.uhid == old_uhid).all()
        for n in notes:
            if str(session.id) in n.session_ids:
                existing_target = db.query(Note).filter(
                    Note.uhid == target_uhid,
                    Note.visit_date == n.visit_date,
                    Note.template_id == n.template_id,
                    Note.id != n.id,
                ).first()
                if existing_target:
                    existing_target.field_values = {**existing_target.field_values, **n.field_values}
                    if str(session.id) not in existing_target.session_ids:
                        existing_target.session_ids = existing_target.session_ids + [str(session.id)]
                    db.delete(n)
                else:
                    n.uhid = target_uhid
        db.commit()

    fields_to_save = dict(payload.field_values)
    existing_notes = dict(fields_to_save.get("__normalized_notes__") or {})
    if payload.junior_normalized_note is not None:
        existing_notes["junior"] = payload.junior_normalized_note
    if payload.senior_normalized_note is not None:
        existing_notes["senior"] = payload.senior_normalized_note
    if existing_notes:
        fields_to_save["__normalized_notes__"] = existing_notes

    # Persist any manually typed/edited transcripts and English translations to session if provided
    if payload.nurse_transcript and payload.nurse_transcript.strip():
        lines = transcript_service.lines_from_pair(
            payload.nurse_transcript.strip(),
            payload.nurse_english_translation,
        )
        transcript_service.save_transcript(db, session.id, lines, role="nurse")
    if payload.junior_transcript and payload.junior_transcript.strip():
        lines = transcript_service.lines_from_pair(
            payload.junior_transcript.strip(),
            payload.junior_english_translation,
        )
        transcript_service.save_transcript(db, session.id, lines, role="junior_doctor")
    if payload.senior_transcript and payload.senior_transcript.strip():
        lines = transcript_service.lines_from_pair(
            payload.senior_transcript.strip(),
            payload.senior_english_translation,
        )
        transcript_service.save_transcript(db, session.id, lines, role="senior_doctor")

    note = note_service.save_field_values(
        db=db,
        uhid=session.uhid,
        template_id=session.template_id,
        session_id=session.id,
        field_values=fields_to_save,
    )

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
        "diffs": diffs,
    }


@router.post("/approve")
def approve(payload: ApproveRequest, db: DBSession = Depends(get_db)):
    session = get_session(db, payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    target_uhid = payload.uhid.strip() if payload.uhid and payload.uhid.strip() else session.uhid
    if target_uhid != session.uhid:
        old_uhid = session.uhid
        session.uhid = target_uhid
        from models.note import Note
        notes = db.query(Note).filter(Note.uhid == old_uhid).all()
        for n in notes:
            if str(session.id) in n.session_ids:
                existing_target = db.query(Note).filter(
                    Note.uhid == target_uhid,
                    Note.visit_date == n.visit_date,
                    Note.template_id == n.template_id,
                    Note.id != n.id,
                ).first()
                if existing_target:
                    existing_target.field_values = {**existing_target.field_values, **n.field_values}
                    if str(session.id) not in existing_target.session_ids:
                        existing_target.session_ids = existing_target.session_ids + [str(session.id)]
                    db.delete(n)
                else:
                    n.uhid = target_uhid
        db.commit()

    # Signing needs the PIN. Checked here rather than only in the browser: a
    # dialog the client can skip is not a control, and this is the step that
    # puts a doctor's signature on a clinical record.
    if session.role.upper() in SIGNING_ROLES and payload.pin != APPROVAL_PIN:
        logger.warning(f"Rejected approval for {session.username}: wrong or missing PIN")
        raise HTTPException(status_code=403, detail="Incorrect PIN")

    note = note_service.approve_note(
        db=db,
        uhid=session.uhid,
        template_id=session.template_id,
        session_id=session.id,
        role=session.role,
        username=session.username,
        field_values=payload.field_values,
    )
    if note is None:
        raise HTTPException(status_code=404, detail="No note for this visit — generate first")

    session.status = "completed"
    session.completed_at = func.now()
    db.commit()

    logger.info(f"Note {note.id} approved by {session.username} ({session.role})")

    return {
        "note_id": str(note.id),
        "field_values": note.field_values,
        "approvals": note.approvals,
    }