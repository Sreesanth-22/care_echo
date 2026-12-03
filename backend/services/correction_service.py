"""Extensible clinical terminology correction layer.

Currently active: Drug correction against the hospital `formulary_drugs` table.
Additional terminology correctors (e.g. diagnoses, investigations) can be
registered in `_TERMINOLOGY_CORRECTORS` in the future.
"""

from difflib import SequenceMatcher
import re
from sqlalchemy.orm import Session as DBSession
from services import drug_service

_DOSAGE_TAIL_RE = re.compile(
    r"\b(\d+(?:\.\d+)?\s*(?:mg|mcg|g|gm|ml|iu|units?|%|tabs?|caps?)\b.*)$",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")

HIGH_CONFIDENCE_THRESHOLD = 0.85
CANDIDATE_THRESHOLD = 0.48


def _norm(text: str) -> str:
    return " ".join(_NON_ALNUM_RE.sub(" ", (text or "").lower()).split())


def _split_drug_and_dose(raw_drug: str) -> tuple[str, str]:
    text = (raw_drug or "").strip()
    m = _DOSAGE_TAIL_RE.search(text)
    if not m:
        return text, ""
    base = text[: m.start()].strip(" -,")
    dose = m.group(1).strip()
    return (base or text), dose


def _score_drug(query_norm: str, candidate_norm: str) -> float:
    if not query_norm or not candidate_norm:
        return 0.0
    if query_norm == candidate_norm:
        return 1.0
    if candidate_norm.startswith(query_norm) or query_norm.startswith(candidate_norm):
        return 0.88 if len(query_norm) >= 4 else 0.72
    ratio = SequenceMatcher(None, query_norm, candidate_norm).ratio()
    # Boost if first token matches closely (common with brand + strength)
    q_first = query_norm.split()[0]
    c_first = candidate_norm.split()[0]
    first_ratio = SequenceMatcher(None, q_first, c_first).ratio()
    return max(ratio, 0.7 * first_ratio + 0.3 * ratio)


def search_formulary(db: DBSession, query: str, limit: int = 8) -> list[dict]:
    """Search cached `formulary_drugs` by drug_name or chemical_name."""
    q_norm = _norm(query)
    if not q_norm:
        return []
    formulary = drug_service.get_formulary_drugs(db)
    scored = []
    for row in formulary:
        d_name = row.get("drug_name") or ""
        c_name = row.get("chemical_name") or ""
        d_norm = _norm(d_name)
        c_norm = _norm(c_name)
        s = max(_score_drug(q_norm, d_norm), 0.9 * _score_drug(q_norm, c_norm))
        if q_norm in d_norm or q_norm in c_norm:
            s = max(s, 0.80)
        if s >= CANDIDATE_THRESHOLD:
            scored.append({
                "drug_name": d_name,
                "chemical_name": c_name,
                "score": round(s, 3),
            })
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


def correct_medications(db: DBSession, field_values: dict) -> tuple[dict, dict]:
    """Correct `medications` list against `formulary_drugs`.

    Returns (updated_field_values, medication_ambiguities) where
    `medication_ambiguities` maps row index (str) -> { raw, candidates, message }.
    """
    meds = field_values.get("medications")
    if not isinstance(meds, list) or not meds:
        return field_values, {}

    formulary = drug_service.get_formulary_drugs(db)
    if not formulary:
        return field_values, {}

    # Precompute normalized names once per call on cached list
    indexed = [
        (row.get("drug_name") or "", row.get("chemical_name") or "", _norm(row.get("drug_name") or ""), _norm(row.get("chemical_name") or ""))
        for row in formulary
    ]

    updated_meds = []
    med_ambiguities = {}

    for idx, item in enumerate(meds):
        if isinstance(item, str):
            item_obj = {"drug": item}
        elif isinstance(item, dict):
            item_obj = dict(item)
        else:
            updated_meds.append(item)
            continue

        raw_drug = (item_obj.get("drug") or "").strip()
        if not raw_drug:
            updated_meds.append(item_obj)
            continue

        # Skip if already explicitly selected/verified by user
        if item_obj.get("formulary_verified"):
            updated_meds.append(item_obj)
            continue

        base_name, dose_tail = _split_drug_and_dose(raw_drug)
        full_norm = _norm(raw_drug)
        base_norm = _norm(base_name)

        best_matches = []
        for d_name, c_name, d_norm, c_norm in indexed:
            s_full = _score_drug(full_norm, d_norm)
            s_base = _score_drug(base_norm, d_norm)
            s_chem = 0.9 * _score_drug(base_norm, c_norm)
            score = max(s_full, s_base, s_chem)
            if score >= CANDIDATE_THRESHOLD:
                best_matches.append({
                    "drug_name": d_name,
                    "chemical_name": c_name,
                    "score": round(score, 3),
                })

        best_matches.sort(key=lambda x: x["score"], reverse=True)
        top = best_matches[0] if best_matches else None

        if top and top["score"] >= HIGH_CONFIDENCE_THRESHOLD:
            matched_name = top["drug_name"]
            if dose_tail and dose_tail.lower() not in matched_name.lower():
                item_obj["drug"] = f"{matched_name} {dose_tail}".strip()
            else:
                item_obj["drug"] = matched_name
            item_obj["chemical_name"] = top["chemical_name"]
            item_obj["formulary_matched"] = True
        else:
            item_obj["formulary_matched"] = False
            med_ambiguities[str(idx)] = {
                "raw": raw_drug,
                "message": "Uncertain drug match — select from formulary or type manually",
                "candidates": best_matches[:5],
            }

        updated_meds.append(item_obj)

    new_values = dict(field_values)
    new_values["medications"] = updated_meds
    return new_values, med_ambiguities


# Registry for future terminology correctors (e.g. diagnoses, investigations)
_TERMINOLOGY_CORRECTORS = [
    ("medications", correct_medications),
]


def correct_draft_fields(db: DBSession, field_values: dict) -> tuple[dict, dict]:
    """Run all active terminology correctors on `field_values`."""
    current = dict(field_values or {})
    ambiguities = {}
    for domain, fn in _TERMINOLOGY_CORRECTORS:
        current, domain_amb = fn(db, current)
        if domain_amb:
            ambiguities[domain] = domain_amb
    return current, ambiguities
