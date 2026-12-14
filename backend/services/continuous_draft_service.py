"""Continuous real-time draft note generator with provenance and Jr/Sr diff tracking."""

import asyncio
import copy
import json
import logging
import re
from datetime import datetime, timezone
from sqlalchemy.orm import Session as DBSession, object_session

from models.note import Note
from services import (
    consolidation_service,
    correction_service,
    drug_service,
    llm_service,
    note_service,
    recording_service,
    response_parser,
    template_service,
    transcript_service,
)

logger = logging.getLogger(__name__)

NURSE_SECTION_IDS = {"vitals", "allergy"}

# Keep the prompt inside Groq's tokens-per-minute budget; cut on segment boundaries.
_MAX_TRANSCRIPT_CHARS = 8500
_UNGROUNDED_MSG = "No transcript evidence was cited for this value — please verify."
_YN = {"YES": True, "NO": False}
_ASKED_NOT_ANSWERED_MSG = "This was asked but no answer was heard — please confirm."
_YES_NO_TYPES = ("boolean", "boolean_with_text")


def _is_question(text: str) -> bool:
    return (text or "").strip().endswith("?")


def _yes_no_evidence(refs, valid_ids, segments_by_id, lines_by_id) -> str:
    """'answer' when a cited line can carry an answer, 'question' when every
    cited line is only a question, 'none' when nothing in the transcript is cited."""
    found = []
    for r in refs if isinstance(refs, list) else []:
        if not isinstance(r, dict):
            continue
        sid = _normalize_segment_id(r.get("segment_id", ""), valid_ids, r.get("quote", ""), segments_by_id)
        if sid:
            found.append(sid)
    if not found:
        return "none"
    if all(_is_question(lines_by_id[sid].get("translated") or lines_by_id[sid].get("original")) for sid in found):
        return "question"
    return "answer"


def _guard_yes_no(ai_fields: dict, ai_sources: dict, template: dict, role_upper: str,
                  indexed_lines: list) -> tuple[dict, dict]:
    """A Yes/No answer must rest on something said. Silence, or a question nobody
    answered, is never "No": the model's answer is dropped, and an unanswered
    question is raised for the clinician. Returns (kept fields, new ambiguities)."""
    fields = {f["key"]: f for f in template_service.fields_for_role(template, role_upper)}
    lines_by_id = {l["segment_id"]: l for l in indexed_lines}
    valid_ids = set(lines_by_id)
    segments_by_id = {k: f"{l.get('translated', '')} {l.get('original', '')}".lower() for k, l in lines_by_id.items()}
    kept, raised = {}, {}
    for key, value in ai_fields.items():
        field = fields.get(key) or {}
        if field.get("type") not in _YES_NO_TYPES:
            kept[key] = value
            continue
        answer = value.get("answer") if isinstance(value, dict) else value
        if answer is None:
            kept[key] = value
            continue
        evidence = _yes_no_evidence(ai_sources.get(key), valid_ids, segments_by_id, lines_by_id)
        if evidence == "answer":
            kept[key] = value
            continue
        logger.info(f"Dropped unsupported Yes/No answer for {key} ({evidence})")
        if evidence == "question":
            quote = next((r.get("quote", "") for r in ai_sources.get(key) or [] if isinstance(r, dict)), "")
            raised[key] = {"message": _ASKED_NOT_ANSWERED_MSG, "quote": quote}
        if isinstance(value, dict) and (value.get("details") or "").strip():
            kept[key] = {**value, "answer": None}   # keep what was said, not the guessed Yes/No
    return kept, raised

# The schema and draft are resent every cycle: no spaces after JSON separators.
_COMPACT = (",", ":")

_CONTINUOUS_DRAFT_SYSTEM = """You are a clinical documentation assistant updating a live hospital assessment draft from English-translated consultation segments.

STRICT RULES:
1. NEVER invent, infer, assume, or silently fill any clinical fact, vital sign, diagnosis, or medication not explicitly spoken in the transcript segments.
2. Each transcript segment is prefixed with [seg:<segment_id>]. For EVERY field you populate or update (including vitals), record the supporting segment_id(s) and short quote in "source_map".
3. If a detail is ambiguous, contradictory, or unclear (e.g. an unconfirmed symptom, unclear dosage, or garbled drug name), DO NOT guess it into "field_values". Instead, add it to "ambiguities" with a short question/prompt for the doctor or nurse.
4. Never overwrite or return keys listed in LOCKED_FIELDS.
5. For "medications", spell any unclear drug name verbatim as heard so the formulary correction layer can match it.
6. Follow each field's "instructions" in ALLOWED_FIELDS_SCHEMA exactly. Yes/No fields: answer only when the transcript explicitly says so. Silence, or a question nobody answered, is never "No".
7. "textarea" fields: short entries, one per line, never a paragraph; return the whole field. Omit unstated parts. Common abbreviations only (DM, HTN, CKD, OD, BD); durations like "2 wks".
   style "points": "Problem, type/site, key detail, duration, treatment", e.g. "Chest pain, on exertion, 2 wks"; negatives on one line: "No: fever, vomiting".
   style "statements": one short plain sentence per line, e.g. "Keep salt below 5 g a day."
8. Return ONLY the fields you add or change this turn. Omit unchanged and unmentioned fields; never return empty strings, empty lists or placeholder text.
9. Return ONLY a valid JSON object with exactly three keys:
{
  "field_values": { "<field_key>": <value> },
  "source_map": { "<field_key>": [{ "segment_id": "<id>", "quote": "<short english quote>" }] },
  "ambiguities": { "<field_key>": { "message": "<short prompt for clinician>", "quote": "<short quote>" } }
}
"""


def ensure_segment_ids(lines: list | None, role: str) -> list[dict]:
    """Ensure every transcript line dict has a stable `segment_id`."""
    if not lines:
        return []
    norm_role = _normalize_role(role)
    result = []
    for idx, line in enumerate(lines):
        if isinstance(line, dict):
            item = dict(line)
            if not item.get("segment_id"):
                item["segment_id"] = f"{norm_role}_{idx}"
            result.append(item)
        else:
            text = str(line).strip()
            if text:
                result.append({
                    "segment_id": f"{norm_role}_{idx}",
                    "original": text,
                    "translated": text,
                })
    return result


def _normalize_role(role: str | None) -> str:
    r = (role or "senior_doctor").strip().lower()
    if r == "nurse":
        return "nurse"
    if r in ("junior", "junior_doctor"):
        return "junior_doctor"
    return "senior_doctor"


def _role_upper(norm_role: str) -> str:
    return {
        "nurse": "NURSE",
        "junior_doctor": "JUNIOR_DOCTOR",
        "senior_doctor": "SENIOR_DOCTOR",
    }[norm_role]


def _doctor_field_keys(template: dict) -> set[str]:
    keys = set()
    for section in template.get("sections", []):
        sec_id = section.get("section_id") or section.get("id") or ""
        if sec_id not in NURSE_SECTION_IDS:
            for f in section.get("fields", []):
                keys.add(f["key"])
    return keys


def _canon(value):
    """YES/NO strings and true/false are the same answer when comparing Jr vs Sr."""
    if isinstance(value, str) and value.strip().upper() in _YN:
        return _YN[value.strip().upper()]
    if isinstance(value, dict) and "answer" in value:
        return {**value, "answer": _canon(value.get("answer"))}
    return value


def compute_jr_sr_diffs(template: dict, jr_values: dict | None, current_values: dict | None) -> dict:
    """Compute field-level differences between Jr. Doctor and Sr. Doctor on doctor-section fields."""
    if not jr_values:
        return {}
    doc_keys = _doctor_field_keys(template)
    curr = current_values or {}
    diffs = {}
    for key in doc_keys:
        jr_val = _canon(jr_values.get(key))
        sr_val = _canon(curr.get(key))
        if jr_val != sr_val and (jr_val is not None or sr_val is not None):
            # Ignore empty vs None equivalence
            if (jr_val in (None, "", [])) and (sr_val in (None, "", [])):
                continue
            diffs[key] = {"jr": jr_val, "sr": sr_val}
    return diffs


def _format_indexed_english(lines: list[dict], max_chars: int | None = None) -> str:
    """One `[seg:<id>] text` row per segment. With max_chars, keep the most recent
    whole segments that fit (a character slice used to cut a row in half)."""
    rows = [r for r in (_row_for(line) for line in lines) if r]
    if max_chars is None:
        return "\n".join(rows)
    kept, total = [], 0
    for row in reversed(rows):
        if kept and total + len(row) + 1 > max_chars:
            break
        kept.append(row)
        total += len(row) + 1
    return "\n".join(reversed(kept))


def _row_for(line: dict) -> str | None:
    seg_id = line.get("segment_id", "")
    eng = (line.get("translated") or line.get("original") or "").strip()
    if not eng:
        return None
    if line.get("translation_failed") or transcript_service.needs_translation(
        line.get("original"), line.get("translated")
    ):
        eng = f"(untranslated Tamil) {(line.get('original') or eng).strip()}"
    return f"[seg:{seg_id}] {eng}"


def _line_fingerprint(line: dict | None) -> str:
    if not isinstance(line, dict):
        return ""
    return (line.get("original") or line.get("translated") or "").strip()[:80]


def _resume_point(lines: list[dict], progress: dict | None, bounds: list | None = None) -> int:
    """Index of the first line the draft has not read yet for this role.

    When the transcript no longer matches what was read, the take that changed
    is read again from its start (Stop replaced its live lines with the
    re-transcription); earlier takes are not read twice. Without take
    information (or a pasted transcript) it starts again from 0.
    """
    if not isinstance(progress, dict):
        return 0
    upto = progress.get("upto")
    if not isinstance(upto, int) or upto <= 0:
        return 0
    if upto <= len(lines) and _line_fingerprint(lines[upto - 1]) == progress.get("last", ""):
        return upto
    if bounds:
        take = recording_service.take_at(bounds, min(upto, len(lines)) - 1)
        if take is not None:
            return min(take["start"], len(lines))
    return 0


def _origin_for(key: str, ai_sources: dict, bounds: list, norm_role: str, upto: int):
    """Which take a new value came from: the take of the first line the model
    cited for it, else the take of the newest line read. Returns (origin, quote)."""
    idx, quote = None, ""
    for ref in (ai_sources.get(key) or []) if isinstance(ai_sources, dict) else []:
        if not isinstance(ref, dict):
            continue
        m = re.fullmatch(rf"{norm_role}_(\d+)", str(ref.get("segment_id", "")).strip())
        if m:
            idx, quote = int(m.group(1)), str(ref.get("quote") or "")
            break
    take = recording_service.take_at(bounds, idx if idx is not None else max(upto - 1, 0))
    if take is None:
        return None, quote
    return ({"role": norm_role, "take": take["take_no"], "recording_id": take["recording_id"],
             "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}, quote)


def _take_bounds(db, session, norm_role: str, total: int) -> list:
    """Take boundaries for this role, or [] when there are none (older data, tests)."""
    try:
        return recording_service.take_bounds(db, session.id, norm_role, total)
    except Exception as e:
        logger.debug(f"no take information for {norm_role}: {e}")
        return []


def _role_lines(session, norm_role: str) -> list:
    if norm_role == "nurse":
        return session.nurse_transcript or []
    if norm_role == "junior_doctor":
        return session.junior_transcript or []
    return session.transcript or []


def unread_counts(session, note) -> dict:
    """Transcript lines per role that the draft has not read into the form yet.

    Only lines with text count (empty ones are skipped by the draft anyway), so a
    visit whose draft finished shows {}.
    """
    if session is None or (note is not None and note_service.is_signed(note)):
        return {}           # a signed note is final; the draft no longer writes to it
    progress = (getattr(note, "draft_progress", None) or {}) if note is not None else {}
    db = object_session(session)
    out = {}
    for norm_role in ("nurse", "junior_doctor", "senior_doctor"):
        lines = ensure_segment_ids(_role_lines(session, norm_role), norm_role)
        bounds = _take_bounds(db, session, norm_role, len(lines)) if db is not None else []
        start = _resume_point(lines, progress.get(norm_role), bounds)
        n = sum(1 for line in lines[start:] if _row_for(line) is not None)
        if n:
            out[norm_role] = n
    return out


def _select_window(lines: list[dict], start: int, max_chars: int) -> tuple[str, int, bool]:
    """Pick the transcript text for one draft cycle.

    Every unread line (from `start`) is sent, oldest first, before anything
    else; if they do not all fit, the cycle takes as many as fit and reports
    itself behind so the next one carries on from there. Room left over is
    filled with the most recent already-read lines, as context.

    Returns (text, new_upto, behind).
    """
    unread = []
    used = 0
    upto = start
    for idx in range(start, len(lines)):
        row = _row_for(lines[idx])
        if row is None:
            upto = idx + 1
            continue
        if unread and used + len(row) + 1 > max_chars:
            break
        unread.append(row)
        used += len(row) + 1
        upto = idx + 1
    behind = upto < len(lines)

    context = []
    for idx in range(start - 1, -1, -1):
        row = _row_for(lines[idx])
        if row is None:
            continue
        if used + len(row) + 1 > max_chars:
            break
        context.append(row)
        used += len(row) + 1
    return "\n".join(list(reversed(context)) + unread), upto, behind


def _ui_value(value, field: dict):
    """Store what the form edits: true/false, and {answer, details}."""
    t = field.get("type")
    if t == "boolean" and isinstance(value, str):
        return _YN.get(value.strip().upper(), None)
    if t == "boolean_with_text" and isinstance(value, dict):
        ans = value.get("answer")
        return {
            "answer": _YN.get(ans.strip().upper(), None) if isinstance(ans, str) else ans,
            "details": value.get("details") or value.get("text") or "",
        }
    return value


def _is_noop(value, field: dict) -> bool:
    """A Yes/No-with-text value that says nothing must not replace what is there."""
    if field.get("type") == "boolean_with_text" and isinstance(value, dict):
        return value.get("answer") is None and (value.get("details") or "").strip() in ("", "Not discussed")
    return False


def _normalize_ai_fields(raw, template: dict, role_upper: str) -> dict:
    """Run model output through the template's own rules (the same ones the legacy
    parser enforces) before it can touch the note."""
    if not isinstance(raw, dict):
        return {}
    cleaned = response_parser.normalize_updates(raw, template, role_upper)
    fields = {f["key"]: f for f in template_service.fields_for_role(template, role_upper)}
    out = {}
    for key, value in cleaned.items():
        ui = _ui_value(value, fields[key])
        if not _is_noop(ui, fields[key]):
            out[key] = ui
    return out


def _merge_medication_ambiguity(prev, ai_amb, rows: dict, med_locked: bool, ungrounded: bool):
    """Shape: {"message", "rows": {"<row index>": {...}}, "origin": "ai"?}.
    The model's own flag (e.g. unclear dosage) persists until the clinician edits
    the list; per-row formulary flags are recomputed every cycle."""
    note = None
    if not med_locked:
        if isinstance(ai_amb, dict) and ai_amb.get("message"):
            note = {"message": ai_amb["message"], "quote": ai_amb.get("quote", "")}
        elif ungrounded:
            note = {"message": _UNGROUNDED_MSG, "quote": ""}
        elif isinstance(prev, dict) and prev.get("origin") == "ai" and prev.get("message") not in (None, _UNGROUNDED_MSG):
            note = {"message": prev["message"], "quote": prev.get("quote", "")}
    if not note and not rows:
        return None
    out = {"rows": rows or {}}
    if note:
        out.update(note)
        out["origin"] = "ai"
    else:
        n = len(rows)
        out["message"] = f"{n} medication{'s' if n != 1 else ''} need confirmation — pick the formulary entry or type it."
    return out


async def generate_continuous_draft(
    db: DBSession,
    session,
    role: str,
    transcript_lines: list | None = None,
) -> dict:
    """Generate/update draft note from background English transcripts with drug correction & provenance."""
    norm_role = _normalize_role(role)
    role_upper = _role_upper(norm_role)

    template = template_service.load_template(session.template_id)
    if not template:
        raise ValueError(f"Unknown template: {session.template_id}")

    if transcript_lines is None:
        if norm_role == "nurse":
            transcript_lines = session.nurse_transcript or []
        elif norm_role == "junior_doctor":
            transcript_lines = session.junior_transcript or []
        else:
            transcript_lines = session.transcript or []

    indexed_lines = ensure_segment_ids(transcript_lines, norm_role)

    note = note_service.get_or_create_note_for_session(db, session)
    if getattr(db, "new", None) or getattr(db, "dirty", None):
        # A new note, or a new session link: commit it before the model call,
        # so a second request for the same visit finds it instead of colliding.
        db.commit()
        db.refresh(note)

    locked = set(note.locked_fields or [])
    current_values = dict(note.field_values or {})
    existing_source_map = dict(note.source_map or {})
    existing_ambiguities = dict(note.ambiguities or {})

    def _unchanged(status: str = "ok", message: str | None = None, behind: bool = False) -> dict:
        out = {
            "note_id": str(note.id),
            "field_values": current_values,
            "jr_field_values": note.jr_field_values or {},
            "locked_fields": list(locked),
            "source_map": existing_source_map,
            "ambiguities": existing_ambiguities,
            "diffs": compute_jr_sr_diffs(template, note.jr_field_values, current_values),
            "conflicts": getattr(note, "conflicts", None) or {},
            "draft_status": status,
            "draft_behind": behind,
        }
        if message:
            out["draft_message"] = message
        return out

    # A signed note is final: the live draft stops writing to it, quietly, so
    # a screen still open after sign-off doesn't show errors.
    if note_service.is_signed(note):
        return _unchanged("signed", note_service.locked_message(note))

    # Read every line exactly once, in order: start where the last successful
    # cycle stopped. (Sending only the latest ~8.5k characters meant lines that
    # arrived during a failed cycle could scroll out and never reach the form.)
    bounds = _take_bounds(db, session, norm_role, len(indexed_lines))
    start = _resume_point(indexed_lines, (note.draft_progress or {}).get(norm_role), bounds)
    indexed_text, upto, behind = _select_window(indexed_lines, start, _MAX_TRANSCRIPT_CHARS)
    if start >= len(indexed_lines) or not indexed_text.strip():
        return _unchanged()

    role_fields = template_service.fields_for_role(template, role_upper)
    allowed_keys = {f["key"] for f in role_fields}
    schema_desc = [
        {
            "key": f["key"],
            "label": f.get("label", f["key"]),
            "type": f["type"],
            **({"options": f["options"]} if "options" in f else {}),
            **({"item_fields": f["item_fields"]} if "item_fields" in f else {}),
            **({"style": f["style"]} if f.get("style") else {}),
            **({"instructions": f["instructions"]} if f.get("instructions") else {}),
        }
        for f in role_fields
    ]

    def _prompt(text: str) -> str:
        return (
            f"ROLE: {role_upper}\n"
            f"LOCKED_FIELDS (do not modify): {json.dumps(sorted(locked), separators=_COMPACT)}\n"
            f"CURRENT_DRAFT: {json.dumps({k: v for k, v in current_values.items() if k in allowed_keys}, ensure_ascii=False, separators=_COMPACT)}\n"
            f"ALLOWED_FIELDS_SCHEMA: {json.dumps(schema_desc, ensure_ascii=False, separators=_COMPACT)}\n\n"
            f"ENGLISH_TRANSCRIPT_SEGMENTS:\n{text}"
        )

    async def _ask(text: str) -> dict:
        raw = await llm_service.generate(
            system=_CONTINUOUS_DRAFT_SYSTEM,
            user=_prompt(text),
            json_mode=True,
            max_tokens=900,
        )
        return response_parser._load_json(raw) or {}

    # A reply cut off at max_tokens, unreadable JSON or a failed call must not
    # cost the clinician anything: retry once on half the new lines, and if that
    # fails too keep the current draft and report it, without marking the lines
    # as read, so the next cycle sends them again.
    try:
        parsed = await _ask(indexed_text)
    except RuntimeError as first_error:
        logger.warning(f"Draft cycle failed ({norm_role}, lines {start}-{upto}): {first_error}")
        half_text, half_upto, _ = _select_window(indexed_lines, start, _MAX_TRANSCRIPT_CHARS // 2)
        if half_upto >= upto or not half_text.strip():
            return _unchanged("incomplete", "The draft could not be updated this time; it will retry.", True)
        try:
            parsed = await _ask(half_text)
            indexed_text, upto, behind = half_text, half_upto, True
        except RuntimeError as second_error:
            logger.warning(f"Draft retry failed ({norm_role}): {second_error}")
            return _unchanged("incomplete", "The draft could not be updated this time; it will retry.", True)
    raw_ai_fields = parsed.get("field_values") if isinstance(parsed.get("field_values"), dict) else {}
    ai_sources = parsed.get("source_map") if isinstance(parsed.get("source_map"), dict) else {}
    ai_ambiguities = parsed.get("ambiguities") if isinstance(parsed.get("ambiguities"), dict) else {}

    # The model call takes seconds. Re-read the note under a row lock so edits and
    # locks the clinician saved in the meantime are merged with, not overwritten by,
    # this result. (Everything below works on the fresh copy.)
    db.refresh(note, with_for_update=True)
    if note_service.is_signed(note):        # signed while the model was thinking
        db.rollback()
        return _unchanged("signed", note_service.locked_message(note))
    locked = set(note.locked_fields or [])
    current_values = dict(note.field_values or {})
    existing_source_map = dict(note.source_map or {})
    existing_ambiguities = dict(note.ambiguities or {})

    # Only validated, non-empty changes may touch the note
    ai_fields = _normalize_ai_fields(raw_ai_fields, template, role_upper)
    ai_fields, yes_no_questions = _guard_yes_no(ai_fields, ai_sources, template, role_upper, indexed_lines)

    # Snapshot Jr. Doctor values before Sr. Doctor overwrites doctor fields.
    # Only when a Jr. actually took part, or Sr.'s own first draft would become "Jr.".
    jr_values = dict(note.jr_field_values or {})
    doc_keys = _doctor_field_keys(template)
    if norm_role == "senior_doctor" and not jr_values and getattr(session, "junior_transcript", None):
        snapshot = {k: current_values[k] for k in doc_keys if k in current_values}
        if snapshot:
            jr_values = snapshot

    # Merge AI fields respecting allowed role keys & manual locks. With take
    # information, every value is weighed against the one already there (see
    # consolidation_service): a different recording saying something else is a
    # conflict for a clinician to pick, not a silent overwrite.
    fields_by_key = {f["key"]: f for f in role_fields}
    conflicts = copy.deepcopy(getattr(note, "conflicts", None) or {})
    applied = set()
    for key, val in ai_fields.items():
        if key not in allowed_keys or key in locked:
            continue
        if not bounds:
            current_values[key] = val
            applied.add(key)
            continue
        origin, quote = _origin_for(key, ai_sources, bounds, norm_role, upto)
        apply, merged = consolidation_service.merge_value(
            key=key, field=fields_by_key.get(key, {}), new_value=val,
            cur_value=current_values.get(key), new_origin=origin, conflicts=conflicts,
            role=norm_role, doc_keys=doc_keys, quote=quote)
        if apply:
            current_values[key] = merged
            applied.add(key)
    in_conflict = {c.get("field") for c in consolidation_service.open_conflicts(conflicts).values()}

    # Drug resolution (formulary_drugs): generics stay generic, ambiguous names are
    # flagged, locked (clinician-edited) lists are never rewritten. CPU-bound, so it
    # runs off the event loop; the formulary is read here to keep DB use on this thread.
    formulary = drug_service.get_formulary_drugs(db)
    current_values, corr_ambiguities = await asyncio.to_thread(
        correction_service.correct_draft_fields, None, current_values, locked, formulary
    )

    # Update provenance map with explicit role tag and normalized segment_id
    valid_ids = {l["segment_id"] for l in indexed_lines}
    segments_by_id = {
        l["segment_id"]: f"{l.get('translated', '')} {l.get('original', '')}".lower()
        for l in indexed_lines
    }
    grounded = set()
    for key, refs in ai_sources.items():
        if key not in allowed_keys or key in locked or not isinstance(refs, list):
            continue
        tagged = []
        for r in refs:
            if not isinstance(r, dict):
                continue
            resolved_id = _normalize_segment_id(
                r.get("segment_id", ""), valid_ids, r.get("quote", ""), segments_by_id
            )
            if resolved_id:
                tagged.append({
                    "role": norm_role,
                    "segment_id": resolved_id,
                    "quote": r.get("quote", ""),
                })
        if tagged and bounds and key not in applied:
            # Kept (same value from another take) or in conflict: the current
            # value's sources stay; a matching take is added as a second source.
            if key not in in_conflict:
                have = {(t.get("role"), t.get("segment_id")) for t in existing_source_map.get(key) or []}
                existing_source_map[key] = list(existing_source_map.get(key) or []) + [
                    t for t in tagged if (t["role"], t["segment_id"]) not in have]
            continue
        if tagged:
            existing_source_map[key] = tagged
            grounded.add(key)

    # Ambiguities stay until a clinician acts: editing a field locks it and clears its
    # flag. (They used to be wiped every cycle, so an open question could vanish
    # without anyone answering it.)
    for k in list(existing_ambiguities):
        if k == "medications":
            continue
        msg = (existing_ambiguities[k] or {}).get("message")
        if k in locked or (k in grounded and msg == _UNGROUNDED_MSG) or (k in applied and msg == _ASKED_NOT_ANSWERED_MSG):
            existing_ambiguities.pop(k, None)
    for k, amb in ai_ambiguities.items():
        if k in allowed_keys and k not in locked and k != "medications" and isinstance(amb, dict):
            existing_ambiguities[k] = amb
    for k, amb in yes_no_questions.items():
        if k in allowed_keys and k not in locked and current_values.get(k) is None:
            existing_ambiguities.setdefault(k, amb)
    # A value the model applied but could not point to in the transcript is shown as
    # needing verification instead of passing silently.
    for k in sorted(applied - grounded):
        if k != "medications" and k not in existing_ambiguities:
            existing_ambiguities[k] = {"message": _UNGROUNDED_MSG, "quote": ""}

    med_amb = _merge_medication_ambiguity(
        existing_ambiguities.get("medications"),
        ai_ambiguities.get("medications") if "medications" in allowed_keys else None,
        corr_ambiguities.get("medications") or {},
        med_locked="medications" in locked,
        ungrounded="medications" in (applied - grounded),
    )
    if med_amb:
        existing_ambiguities["medications"] = med_amb
    else:
        existing_ambiguities.pop("medications", None)

    # Mirror Jr. Doctor updates into jr_field_values when Jr. is active
    if norm_role == "junior_doctor":
        for k in doc_keys:
            if k in current_values:
                jr_values[k] = current_values[k]

    note.field_values = current_values
    note.jr_field_values = jr_values
    note.source_map = existing_source_map
    note.ambiguities = existing_ambiguities
    if bounds:
        note.conflicts = conflicts
    note.draft_progress = {
        **(note.draft_progress or {}),
        norm_role: {"upto": upto, "last": _line_fingerprint(indexed_lines[upto - 1]) if upto else ""},
    }
    if str(session.id) not in (note.session_ids or []):
        note.session_ids = (note.session_ids or []) + [str(session.id)]

    db.commit()
    db.refresh(note)

    # A note version once a finished take has been read in full.
    if bounds:
        try:
            if note_service.snapshot_finished_takes(db, note, bounds, upto, norm_role,
                                                    getattr(session, "username", None)):
                db.commit()
                db.refresh(note)
        except Exception as e:
            db.rollback()
            logger.error(f"take-finished note version not saved: {type(e).__name__}: {e}")

    diffs = compute_jr_sr_diffs(template, note.jr_field_values, note.field_values)
    return {
        "note_id": str(note.id),
        "field_values": note.field_values,
        "jr_field_values": note.jr_field_values or {},
        "locked_fields": list(note.locked_fields or []),
        "source_map": note.source_map or {},
        "ambiguities": note.ambiguities or {},
        "diffs": diffs,
        "conflicts": getattr(note, "conflicts", None) or {},
        "draft_status": "ok",
        "draft_behind": behind,
    }


_MAP_SOURCES_SYSTEM = """You are a clinical provenance linker.
Given a saved clinical assessment (FIELD_VALUES) and indexed English transcript segments ([seg:<segment_id>] ...), map each populated field key (including vitals) to the transcript segment_id(s) that support it.

RULES:
1. Do NOT invent or modify any field values.
2. Only link a field to a segment_id if that segment clearly supports that field value.
3. Return ONLY the exact <segment_id> inside [seg:<segment_id>] (for example "nurse_0", "junior_doctor_2", "senior_doctor_1").
4. Return ONLY a valid JSON object:
{
  "source_map": {
    "<field_key>": [{ "role": "nurse|junior_doctor|senior_doctor", "segment_id": "<segment_id>", "quote": "<short quote>" }]
  }
}
"""


def _normalize_segment_id(raw_id: str, valid_ids: set[str], quote: str, segments_by_id: dict) -> str | None:
    """Resolve an LLM-returned segment_id (even if prefixed with seg:/role:) or match by quote."""
    sid = (raw_id or "").strip()
    if sid.startswith("seg:"):
        sid = sid[4:]
    if ":" in sid:
        sid = sid.split(":")[-1]
    if sid in valid_ids:
        return sid
    q = (quote or "").strip().lower()
    if q and len(q) >= 4:
        for cand_id, text in segments_by_id.items():
            if q in text:
                return cand_id
    return None


def _local_match_sources(populated: dict, role_lines: dict) -> dict:
    """Fast zero-LLM provenance matcher for vitals, numbers, drugs, and keyword overlaps."""
    import re
    matched = {}
    all_segs = []
    for r, lines in role_lines.items():
        for line in lines:
            text = f"{line.get('translated') or ''} {line.get('original') or ''}".lower()
            if text.strip():
                all_segs.append((r, line["segment_id"], text, (line.get("original") or "").strip()))

    for key, val in populated.items():
        tokens = set()
        if isinstance(val, str):
            tokens = {t for t in re.findall(r"[a-z0-9./]+", val.lower()) if len(t) >= 2}
        elif isinstance(val, list):
            for item in val:
                s = item.get("drug", "") if isinstance(item, dict) else str(item)
                tokens.update(t for t in re.findall(r"[a-z0-9]+", s.lower()) if len(t) >= 3)
        elif isinstance(val, dict):
            for v2 in val.values():
                if isinstance(v2, str):
                    tokens.update(t for t in re.findall(r"[a-z0-9]+", v2.lower()) if len(t) >= 3)
        elif isinstance(val, bool) and val:
            tokens = {t for t in key.lower().split("_") if len(t) >= 3}

        if not tokens:
            continue

        # Prefer nurse for vitals/allergy, doctors for doctor fields
        scored = []
        for r, seg_id, text, orig in all_segs:
            hits = sum(1 for t in tokens if t in text)
            if hits > 0:
                role_bonus = 0.5 if (key in ("temp", "pulse", "rr", "bp", "bp_lying", "bp_sitting", "bp_standing", "spo2", "height", "weight", "bmi", "drug_allergy") and r == "nurse") else 0.0
                scored.append((hits + role_bonus, r, seg_id, orig[:80]))
        scored.sort(key=lambda x: x[0], reverse=True)
        if scored:
            best_score = scored[0][0]
            matched[key] = [
                {"role": r, "segment_id": sid, "quote": q}
                for sc, r, sid, q in scored[:2]
                if sc >= best_score * 0.7
            ]
    return matched


async def extract_jr_snapshot_if_missing(db: DBSession, session, note: Note) -> dict:
    """Populate `note.jr_field_values` if empty.

    - If Sr. Doctor has NOT recorded (`session.transcript` empty) and has NOT signed,
      the current doctor fields belong to Jr. Doctor alone -> snapshot them as-is
      so zero false Jr-vs-Sr diffs appear.
    - If Sr. Doctor HAS recorded/signed, extract Jr. Doctor's fields from
      `session.junior_transcript` so real Jr-vs-Sr differences are surfaced.
    """
    if not note or (note.jr_field_values and len(note.jr_field_values) > 0):
        return note.jr_field_values or {} if note else {}
    if note_service.is_signed(note):
        return {}

    template = template_service.load_template(session.template_id)
    if not template:
        return {}

    doc_keys = _doctor_field_keys(template)
    sr_has_participated = bool(session.transcript) or (
        "SENIOR_DOCTOR" in (note.approvals or {})
    )

    if not sr_has_participated:
        # Only Jr. Doctor (or Nurse) so far: current doctor fields ARE Jr. Doctor's draft
        snapshot = {
            k: v for k, v in (note.field_values or {}).items()
            if k in doc_keys and v not in (None, "", [])
        }
        if snapshot:
            note.jr_field_values = snapshot
            db.commit()
            db.refresh(note)
        return note.jr_field_values or {}

    jr_lines = ensure_segment_ids(session.junior_transcript or [], "junior_doctor")
    jr_text = _format_indexed_english(jr_lines, max_chars=_MAX_TRANSCRIPT_CHARS)
    if not jr_text.strip():
        return {}

    doc_fields = [
        {
            "key": f["key"],
            "label": f.get("label", f["key"]),
            "type": f["type"],
            **({"options": f["options"]} if "options" in f else {}),
            **({"style": f["style"]} if f.get("style") else {}),
            **({"instructions": f["instructions"]} if f.get("instructions") else {}),
        }
        for f in template_service.fields_for_role(template, "JUNIOR_DOCTOR")
        if f["key"] in doc_keys
    ]

    user_prompt = (
        f"ROLE: JUNIOR_DOCTOR\n"
        f"LOCKED_FIELDS: []\n"
        f"CURRENT_DRAFT: {{}}\n"
        f"ALLOWED_FIELDS_SCHEMA: {json.dumps(doc_fields, ensure_ascii=False, separators=_COMPACT)}\n\n"
        f"ENGLISH_TRANSCRIPT_SEGMENTS:\n{jr_text}"
    )

    raw_response = await llm_service.generate(
        system=_CONTINUOUS_DRAFT_SYSTEM,
        user=user_prompt,
        json_mode=True,
        max_tokens=900,
    )
    parsed = response_parser._load_json(raw_response) or {}
    jr_fields = parsed.get("field_values") if isinstance(parsed.get("field_values"), dict) else {}
    doc_keys = _doctor_field_keys(template)
    cleaned_jr = {
        k: v for k, v in _normalize_ai_fields(jr_fields, template, "JUNIOR_DOCTOR").items()
        if k in doc_keys
    }

    if cleaned_jr:
        cleaned_jr, _ = correction_service.correct_draft_fields(db, cleaned_jr)
        note.jr_field_values = cleaned_jr
        db.commit()
        db.refresh(note)
    return note.jr_field_values or {}


async def map_sources_for_saved_note(db: DBSession, session) -> dict:
    """Generate `source_map` (and missing `jr_field_values`) for an already-saved consultation."""
    note = note_service.get_note_for_session(db, session)
    if note is None:
        note = note_service.get_latest_note(db, session.uhid, session.template_id)
    if note is None or not note.field_values:
        return {"note_id": str(note.id) if note else None, "source_map": {}, "jr_field_values": {}, "diffs": {}}
    if note_service.is_signed(note):
        template = template_service.load_template(session.template_id)
        return {
            "note_id": str(note.id),
            "source_map": note.source_map or {},
            "jr_field_values": note.jr_field_values or {},
            "diffs": compute_jr_sr_diffs(template, note.jr_field_values, note.field_values) if template else {},
        }

    role_lines = {
        "nurse": ensure_segment_ids(session.nurse_transcript or [], "nurse"),
        "junior_doctor": ensure_segment_ids(session.junior_transcript or [], "junior_doctor"),
        "senior_doctor": ensure_segment_ids(session.transcript or [], "senior_doctor"),
    }

    populated = {}
    for k, v in (note.field_values or {}).items():
        if k.startswith("__") or v in (None, "", []):
            continue
        if k == "medications" and isinstance(v, list):
            populated[k] = [m.get("drug", m) if isinstance(m, dict) else m for m in v]
        else:
            populated[k] = v

    # 1. Fast zero-LLM local matching first (avoids Groq rate-limit 429s)
    cleaned_map = _local_match_sources(populated, role_lines)

    # 2. Only call LLM if there are unmapped fields AND we haven't already mapped most fields
    unmapped = {k: v for k, v in populated.items() if k not in cleaned_map}
    if unmapped:
        indexed_blocks = []
        valid_ids = set()
        segments_by_id = {}
        role_by_id = {}
        for r, lines in role_lines.items():
            for line in lines:
                eng = (line.get("translated") or line.get("original") or "").strip()
                orig = (line.get("original") or "").strip()
                if eng or orig:
                    seg_id = line["segment_id"]
                    valid_ids.add(seg_id)
                    role_by_id[seg_id] = r
                    segments_by_id[seg_id] = f"{eng} {orig}".lower()
                    indexed_blocks.append(f"[seg:{seg_id}] {eng or orig}")

        if indexed_blocks:
            # Single compact tail-windowed LLM call to stay well below Groq 7,000 ITPM
            joined = "\n".join(indexed_blocks)
            if len(joined) > 6000:
                joined = joined[-6000:]
            user_prompt = (
                f"FIELD_VALUES:\n{json.dumps(unmapped, ensure_ascii=False)}\n\n"
                f"TRANSCRIPT_SEGMENTS:\n{joined}"
            )
            raw_response = await llm_service.generate(
                system=_MAP_SOURCES_SYSTEM,
                user=user_prompt,
                json_mode=True,
                max_tokens=900,
            )
            parsed = response_parser._load_json(raw_response) or {}
            ai_sources = parsed.get("source_map") if isinstance(parsed.get("source_map"), dict) else {}
            for key, refs in ai_sources.items():
                if key not in unmapped or not isinstance(refs, list):
                    continue
                for r in refs:
                    if not isinstance(r, dict):
                        continue
                    resolved_id = _normalize_segment_id(
                        r.get("segment_id", ""), valid_ids, r.get("quote", ""), segments_by_id
                    )
                    if resolved_id:
                        existing = cleaned_map.setdefault(key, [])
                        if not any(x["segment_id"] == resolved_id for x in existing):
                            existing.append({
                                "role": role_by_id.get(resolved_id, r.get("role", "")),
                                "segment_id": resolved_id,
                                "quote": r.get("quote", ""),
                            })

    note.source_map = cleaned_map
    db.commit()
    db.refresh(note)

    # Also backfill jr_field_values if junior_transcript exists and jr_field_values is empty
    jr_vals = await extract_jr_snapshot_if_missing(db, session, note)
    template = template_service.load_template(session.template_id)
    diffs = compute_jr_sr_diffs(template, jr_vals, note.field_values) if template else {}

    return {
        "note_id": str(note.id),
        "source_map": note.source_map or {},
        "jr_field_values": jr_vals,
        "diffs": diffs,
    }
