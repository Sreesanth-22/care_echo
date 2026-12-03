"""Continuous real-time draft note generator with provenance and Jr/Sr diff tracking."""

import json
import logging
from sqlalchemy.orm import Session as DBSession

from models.note import Note
from services import (
    correction_service,
    llm_service,
    note_service,
    response_parser,
    template_service,
)

logger = logging.getLogger(__name__)

NURSE_SECTION_IDS = {"vitals", "allergy"}

_CONTINUOUS_DRAFT_SYSTEM = """You are a clinical documentation assistant updating a live hospital assessment draft from English-translated consultation segments.

STRICT RULES:
1. NEVER invent, infer, assume, or silently fill any clinical fact, vital sign, diagnosis, or medication not explicitly spoken in the transcript segments.
2. Each transcript segment is prefixed with [seg:<segment_id>]. For EVERY field you populate or update (including vitals), record the supporting segment_id(s) and short quote in "source_map".
3. If a detail is ambiguous, contradictory, or unclear (e.g. an unconfirmed symptom, unclear dosage, or garbled drug name), DO NOT guess it into "field_values". Instead, add it to "ambiguities" with a short question/prompt for the doctor or nurse.
4. Never overwrite or return keys listed in LOCKED_FIELDS.
5. For "medications", spell any unclear drug name verbatim as heard so the formulary correction layer can match it.
6. Return ONLY a valid JSON object with exactly three keys:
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


def compute_jr_sr_diffs(template: dict, jr_values: dict | None, current_values: dict | None) -> dict:
    """Compute field-level differences between Jr. Doctor and Sr. Doctor on doctor-section fields."""
    if not jr_values:
        return {}
    doc_keys = _doctor_field_keys(template)
    curr = current_values or {}
    diffs = {}
    for key in doc_keys:
        jr_val = jr_values.get(key)
        sr_val = curr.get(key)
        if jr_val != sr_val and (jr_val is not None or sr_val is not None):
            # Ignore empty vs None equivalence
            if (jr_val in (None, "", [])) and (sr_val in (None, "", [])):
                continue
            diffs[key] = {"jr": jr_val, "sr": sr_val}
    return diffs


def _format_indexed_english(lines: list[dict]) -> str:
    rows = []
    for line in lines:
        seg_id = line.get("segment_id", "")
        eng = (line.get("translated") or line.get("original") or "").strip()
        if eng:
            rows.append(f"[seg:{seg_id}] {eng}")
    return "\n".join(rows)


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
    indexed_text = _format_indexed_english(indexed_lines)
    # Keep prompt within Groq's 7k ITPM limit for long consultations
    if len(indexed_text) > 8500:
        indexed_text = indexed_text[-8500:]

    note = note_service.get_visit_note(db, session.uhid, session.template_id)
    if note is None:
        note = Note(
            uhid=session.uhid,
            visit_date=session.created_at.date() if session.created_at else __import__("datetime").date.today(),
            template_id=session.template_id,
            session_ids=[str(session.id)],
            field_values={},
            jr_field_values={},
            locked_fields=[],
            source_map={},
            ambiguities={},
            approvals={},
        )
        db.add(note)
        db.commit()
        db.refresh(note)

    locked = set(note.locked_fields or [])
    current_values = dict(note.field_values or {})
    existing_source_map = dict(note.source_map or {})
    existing_ambiguities = dict(note.ambiguities or {})

    if not indexed_text.strip():
        diffs = compute_jr_sr_diffs(template, note.jr_field_values, current_values)
        return {
            "note_id": str(note.id),
            "field_values": current_values,
            "jr_field_values": note.jr_field_values or {},
            "locked_fields": list(locked),
            "source_map": existing_source_map,
            "ambiguities": existing_ambiguities,
            "diffs": diffs,
        }

    role_fields = template_service.fields_for_role(template, role_upper)
    allowed_keys = {f["key"] for f in role_fields}
    schema_desc = [
        {
            "key": f["key"],
            "label": f.get("label", f["key"]),
            "type": f["type"],
            **({"options": f["options"]} if "options" in f else {}),
            **({"item_fields": f["item_fields"]} if "item_fields" in f else {}),
        }
        for f in role_fields
    ]

    user_prompt = (
        f"ROLE: {role_upper}\n"
        f"LOCKED_FIELDS (do not modify): {json.dumps(sorted(locked))}\n"
        f"CURRENT_DRAFT: {json.dumps({k: v for k, v in current_values.items() if k in allowed_keys}, ensure_ascii=False)}\n"
        f"ALLOWED_FIELDS_SCHEMA: {json.dumps(schema_desc, ensure_ascii=False)}\n\n"
        f"ENGLISH_TRANSCRIPT_SEGMENTS:\n{indexed_text}"
    )

    raw_response = await llm_service.generate(
        system=_CONTINUOUS_DRAFT_SYSTEM,
        user=user_prompt,
        json_mode=True,
        max_tokens=1400,
    )

    parsed = response_parser._load_json(raw_response) or {}
    ai_fields = parsed.get("field_values") if isinstance(parsed.get("field_values"), dict) else {}
    ai_sources = parsed.get("source_map") if isinstance(parsed.get("source_map"), dict) else {}
    ai_ambiguities = parsed.get("ambiguities") if isinstance(parsed.get("ambiguities"), dict) else {}

    # Snapshot Jr. Doctor values before Sr. Doctor overwrites doctor fields
    jr_values = dict(note.jr_field_values or {})
    doc_keys = _doctor_field_keys(template)
    if norm_role == "senior_doctor" and not jr_values:
        jr_values = {k: current_values[k] for k in doc_keys if k in current_values}

    # Merge AI fields respecting allowed role keys & manual locks
    for key, val in ai_fields.items():
        if key not in allowed_keys or key in locked:
            continue
        if val is not None:
            current_values[key] = val

    # Run drug correction layer (formulary_drugs)
    current_values, corr_ambiguities = correction_service.correct_draft_fields(db, current_values)

    # Update provenance map with explicit role tag and normalized segment_id
    valid_ids = {l["segment_id"] for l in indexed_lines}
    segments_by_id = {
        l["segment_id"]: f"{l.get('translated', '')} {l.get('original', '')}".lower()
        for l in indexed_lines
    }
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
        if tagged:
            existing_source_map[key] = tagged

    # Merge ambiguities (clear resolved ones for this role, keep drug candidates)
    for k in list(existing_ambiguities.keys()):
        if k in allowed_keys:
            existing_ambiguities.pop(k, None)
    for k, amb in ai_ambiguities.items():
        if k in allowed_keys and k not in locked:
            existing_ambiguities[k] = amb
    if "medications" in corr_ambiguities:
        existing_ambiguities["medications"] = corr_ambiguities["medications"]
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
    if str(session.id) not in (note.session_ids or []):
        note.session_ids = (note.session_ids or []) + [str(session.id)]

    db.commit()
    db.refresh(note)

    diffs = compute_jr_sr_diffs(template, note.jr_field_values, note.field_values)
    return {
        "note_id": str(note.id),
        "field_values": note.field_values,
        "jr_field_values": note.jr_field_values or {},
        "locked_fields": list(note.locked_fields or []),
        "source_map": note.source_map or {},
        "ambiguities": note.ambiguities or {},
        "diffs": diffs,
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
                role_bonus = 0.5 if (key in ("temp", "pulse", "rr", "bp", "spo2", "height", "weight", "bmi", "drug_allergy") and r == "nurse") else 0.0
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
    jr_text = _format_indexed_english(jr_lines)
    if not jr_text.strip():
        return {}
    if len(jr_text) > 8500:
        jr_text = jr_text[-8500:]

    doc_fields = [
        {
            "key": f["key"],
            "label": f.get("label", f["key"]),
            "type": f["type"],
            **({"options": f["options"]} if "options" in f else {}),
        }
        for f in template_service.fields_for_role(template, "JUNIOR_DOCTOR")
        if f["key"] in doc_keys
    ]

    user_prompt = (
        f"ROLE: JUNIOR_DOCTOR\n"
        f"LOCKED_FIELDS: []\n"
        f"CURRENT_DRAFT: {{}}\n"
        f"ALLOWED_FIELDS_SCHEMA: {json.dumps(doc_fields, ensure_ascii=False)}\n\n"
        f"ENGLISH_TRANSCRIPT_SEGMENTS:\n{jr_text}"
    )

    raw_response = await llm_service.generate(
        system=_CONTINUOUS_DRAFT_SYSTEM,
        user=user_prompt,
        json_mode=True,
        max_tokens=1200,
    )
    parsed = response_parser._load_json(raw_response) or {}
    jr_fields = parsed.get("field_values") if isinstance(parsed.get("field_values"), dict) else {}
    doc_keys = _doctor_field_keys(template)
    cleaned_jr = {k: v for k, v in jr_fields.items() if k in doc_keys and v is not None}

    if cleaned_jr:
        cleaned_jr, _ = correction_service.correct_draft_fields(db, cleaned_jr)
        note.jr_field_values = cleaned_jr
        db.commit()
        db.refresh(note)
    return note.jr_field_values or {}


async def map_sources_for_saved_note(db: DBSession, session) -> dict:
    """Generate `source_map` (and missing `jr_field_values`) for an already-saved consultation."""
    note = note_service.get_visit_note(db, session.uhid, session.template_id)
    if note is None:
        note = (
            db.query(Note)
            .filter(Note.uhid == session.uhid, Note.template_id == session.template_id)
            .order_by(Note.visit_date.desc())
            .first()
        )
    if note is None or not note.field_values:
        return {"note_id": str(note.id) if note else None, "source_map": {}, "jr_field_values": {}, "diffs": {}}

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
                max_tokens=1000,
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
