"""Extensible clinical terminology correction layer.

Currently active: drug resolution against the hospital `formulary_drugs` table,
where `drug_name` is a BRAND and `chemical_name` is the GENERIC.

Rules this layer enforces (a prescription must never change meaning silently):
  * A spoken generic stays generic. It is never rewritten to a brand; brands are
    only offered as `brand_candidates` for the doctor/pharmacy to choose.
  * A spoken brand is auto-corrected only when exactly one formulary brand is a
    clear winner (score >= HIGH_CONFIDENCE_THRESHOLD, lead >= MIN_MARGIN) and its
    strength does not contradict the spoken strength.
  * Everything else becomes an ambiguity with candidates for the clinician.
  * Fields the clinician has already edited (locked) are flagged, never rewritten.
  * The spoken form is kept in `spoken_as`.

Additional terminology correctors (diagnoses, investigations) can be registered
in `_TERMINOLOGY_CORRECTORS`.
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
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")

HIGH_CONFIDENCE_THRESHOLD = 0.85
CANDIDATE_THRESHOLD = 0.48
MIN_MARGIN = 0.08          # winner must lead the runner-up by this much to auto-accept
PREFIX_SCORE_CAP = 0.80    # whole-token prefix matches are candidates, never auto-accepted
FIRST_TOKEN_CAP = 0.84     # agreeing on the first word alone is never enough to auto-accept
STRENGTH_MATCH_BONUS = 0.05
STRENGTH_CONFLICT_PENALTY = 0.15
NAME_SIMILARITY_FLOOR = 0.60   # strength only adjusts names that already look similar
CANDIDATE_WINDOW = 0.25        # show only candidates within this of the best one
CANDIDATE_DISPLAY_FLOOR = 0.55  # below this a 'candidate' is noise, not help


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


def _strip_strength(norm: str) -> str:
    """"atorva 40" -> "atorva": the name without trailing strength numbers."""
    return re.sub(r"(?:\s+\d+(?:\.\d+)?)+$", "", norm).strip() or norm


def _tokens_prefix(short: str, long: str) -> bool:
    """True when `short` is a whole-word prefix of `long` ("ecosprin" of "ecosprin 75")."""
    s, l = short.split(), long.split()
    return 0 < len(s) < len(l) and l[: len(s)] == s


def _score_drug(query_norm: str, candidate_norm: str) -> float:
    if not query_norm or not candidate_norm:
        return 0.0
    if query_norm == candidate_norm:
        return 1.0

    sm = SequenceMatcher(None, query_norm, candidate_norm)
    # Cheap upper bounds first: most of a 9k-row formulary is rejected here.
    if sm.real_quick_ratio() < CANDIDATE_THRESHOLD or sm.quick_ratio() < CANDIDATE_THRESHOLD:
        ratio = 0.0
    else:
        ratio = sm.ratio()
    score = ratio

    q_first, c_first = query_norm.split()[0], candidate_norm.split()[0]
    if ratio > 0 or q_first == c_first:
        first_ratio = 1.0 if q_first == c_first else SequenceMatcher(None, q_first, c_first).ratio()
        score = max(score, min(0.7 * first_ratio + 0.3 * ratio, FIRST_TOKEN_CAP))

    if _tokens_prefix(query_norm, candidate_norm) or (
        _tokens_prefix(candidate_norm, query_norm) and len(candidate_norm) >= 4
    ):
        score = max(score, PREFIX_SCORE_CAP)
    return score


def _strength_adjust(spoken_digits: set, name: str) -> float:
    name_digits = set(_NUM_RE.findall(name))
    if not spoken_digits or not name_digits:
        return 0.0
    return STRENGTH_MATCH_BONUS if spoken_digits & name_digits else -STRENGTH_CONFLICT_PENALTY


def _strength_conflict(spoken_digits: set, name: str) -> bool:
    name_digits = set(_NUM_RE.findall(name))
    return bool(spoken_digits and name_digits and not (spoken_digits & name_digits))


# ---------------------------------------------------------------------------
# Formulary index (built once per formulary list, not once per medication)
# ---------------------------------------------------------------------------

_INDEX_CACHE: dict = {"key": None, "value": None}
_RESOLVE_CACHE: dict = {}


def _formulary_key(formulary: list) -> tuple:
    first = (formulary[0].get("drug_name") if formulary else None)
    last = (formulary[-1].get("drug_name") if formulary else None)
    return (id(formulary), len(formulary), first, last)


def _build_index(formulary: list) -> dict:
    key = _formulary_key(formulary)
    if _INDEX_CACHE["key"] == key:
        return _INDEX_CACHE["value"]

    brands: dict[str, dict] = {}
    generics: dict[str, dict] = {}
    for row in formulary:
        d_name = (row.get("drug_name") or "").strip()
        c_name = (row.get("chemical_name") or "").strip()
        d_norm, c_norm = _norm(d_name), _norm(c_name)
        if d_norm and d_norm not in brands:
            brands[d_norm] = {"name": d_name, "chemical": c_name, "name_norm": _strip_strength(d_norm)}
        if c_norm:
            g = generics.setdefault(c_norm, {"name": c_name, "brands": []})
            if d_name and d_name not in g["brands"]:
                g["brands"].append(d_name)

    index = {"brands": brands, "generics": generics}
    _INDEX_CACHE["key"], _INDEX_CACHE["value"] = key, index
    _RESOLVE_CACHE.clear()
    return index


def _rank_brands(index: dict, full_norm: str, base_norm: str, spoken_digits: set) -> list[dict]:
    out = []
    q_name = _strip_strength(base_norm)
    for d_norm, info in index["brands"].items():
        # A shared strength ("... 40") must not make unrelated names look alike:
        # the drug name itself, strength stripped, has to resemble the query.
        if _score_drug(q_name, info["name_norm"]) < CANDIDATE_THRESHOLD:
            continue
        s_full, s_base = _score_drug(full_norm, d_norm), _score_drug(base_norm, d_norm)
        s = max(s_full, s_base)
        if s >= NAME_SIMILARITY_FLOOR:
            s = min(1.0, max(0.0, s + _strength_adjust(spoken_digits, info["name"])))
        if s >= CANDIDATE_THRESHOLD:
            out.append({"drug_name": info["name"], "chemical_name": info["chemical"],
                        "score": round(s, 3), "kind": "brand"})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def _rank_generics(index: dict, base_norm: str) -> list[dict]:
    out = []
    for g_norm, info in index["generics"].items():
        s = _score_drug(base_norm, g_norm)
        if s >= CANDIDATE_THRESHOLD:
            out.append({"drug_name": info["name"], "chemical_name": info["name"],
                        "score": round(s, 3), "kind": "generic"})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def _clear_winner(ranked: list[dict]) -> bool:
    if not ranked or ranked[0]["score"] < HIGH_CONFIDENCE_THRESHOLD:
        return False
    return len(ranked) == 1 or ranked[0]["score"] - ranked[1]["score"] >= MIN_MARGIN


def _resolve_drug(raw_drug: str, index: dict) -> dict:
    """Decide what a spoken drug string is. Pure function of (string, formulary)."""
    cached = _RESOLVE_CACHE.get(raw_drug)
    if cached is not None:
        return cached

    base_name, dose_tail = _split_drug_and_dose(raw_drug)
    full_norm, base_norm = _norm(raw_drug), _norm(base_name)
    spoken_digits = set(_NUM_RE.findall(raw_drug))

    brands = _rank_brands(index, full_norm, base_norm, spoken_digits)
    generics = _rank_generics(index, base_norm)

    brand_ok = _clear_winner(brands) and not _strength_conflict(spoken_digits, brands[0]["drug_name"])
    generic_ok = _clear_winner(generics)

    result = {"dose_tail": dose_tail}
    if brand_ok and (not generic_ok or brands[0]["score"] >= generics[0]["score"]):
        result.update(kind="brand", match=brands[0])
    elif generic_ok:
        g = generics[0]
        result.update(
            kind="generic",
            match=g,
            brand_candidates=index["generics"][_norm(g["drug_name"])]["brands"][:5],
        )
    else:
        merged = sorted(brands[:5] + generics[:3],
                        key=lambda x: (x["score"], x["kind"] == "generic"), reverse=True)
        if merged:
            cutoff = max(CANDIDATE_DISPLAY_FLOOR, merged[0]["score"] - CANDIDATE_WINDOW)
            merged = [c for c in merged if c["score"] >= cutoff][:5]
        if not merged:
            reason = "no_match"
        elif spoken_digits and brands and _strength_conflict(spoken_digits, brands[0]["drug_name"]):
            reason = "strength_mismatch"
        elif (brands and brands[0]["score"] >= HIGH_CONFIDENCE_THRESHOLD) or \
             (generics and generics[0]["score"] >= HIGH_CONFIDENCE_THRESHOLD):
            reason = "multiple_close_matches"
        else:
            reason = "low_confidence"
        result.update(kind=None, candidates=merged, reason=reason)

    _RESOLVE_CACHE[raw_drug] = result
    return result


_REASON_TEXT = {
    "no_match": "Drug not found in formulary — select from formulary or type manually",
    "strength_mismatch": "Spoken strength does not match the formulary options — select one or type manually",
    "multiple_close_matches": "Several formulary drugs match — select the right one",
    "low_confidence": "Uncertain drug match — select from formulary or type manually",
}


def search_formulary(db: DBSession, query: str, limit: int = 8, formulary: list | None = None) -> list[dict]:
    """Search `formulary_drugs` for autocomplete. Returns brands (`kind: brand`) and
    distinct generics (`kind: generic`) so a doctor can choose generic intent."""
    q_norm = _norm(query)
    if not q_norm:
        return []
    if formulary is None:
        formulary = drug_service.get_formulary_drugs(db)
    index = _build_index(formulary)

    scored = []
    for d_norm, info in index["brands"].items():
        s = _score_drug(q_norm, d_norm)
        if q_norm in d_norm or q_norm in _norm(info["chemical"]):
            s = max(s, 0.80)
        if s >= CANDIDATE_THRESHOLD:
            scored.append({"drug_name": info["name"], "chemical_name": info["chemical"],
                           "score": round(s, 3), "kind": "brand"})
    for g_norm, info in index["generics"].items():
        s = _score_drug(q_norm, g_norm)
        if q_norm in g_norm:
            s = max(s, 0.80)
        if s >= CANDIDATE_THRESHOLD:
            scored.append({"drug_name": info["name"], "chemical_name": info["name"],
                           "score": round(s, 3), "kind": "generic"})
    scored.sort(key=lambda x: (x["score"], x["kind"] == "generic"), reverse=True)
    return scored[:limit]


def correct_medications(
    db: DBSession,
    field_values: dict,
    formulary: list | None = None,
    mutate: bool = True,
) -> tuple[dict, dict]:
    """Resolve the `medications` list against `formulary_drugs`.

    Returns (updated_field_values, medication_ambiguities) where
    `medication_ambiguities` maps row index (str) -> { raw, reason, message, candidates }.

    mutate=False is used for clinician-edited (locked) fields: unresolved rows are
    still flagged, but nothing the clinician typed is rewritten.
    """
    meds = field_values.get("medications")
    if not isinstance(meds, list) or not meds:
        return field_values, {}

    if formulary is None:
        formulary = drug_service.get_formulary_drugs(db)
    if not formulary:
        return field_values, {}
    index = _build_index(formulary)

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

        # Explicitly chosen by the clinician, or already resolved and unchanged.
        if item_obj.get("formulary_verified"):
            updated_meds.append(item_obj)
            continue
        if item_obj.get("formulary_matched") and item_obj.get("resolved_drug") == raw_drug:
            updated_meds.append(item_obj)
            continue

        res = _resolve_drug(raw_drug, index)

        if res["kind"] is None:
            if mutate:
                item_obj["formulary_matched"] = False
            med_ambiguities[str(idx)] = {
                "raw": raw_drug,
                "reason": res["reason"],
                "message": _REASON_TEXT[res["reason"]],
                "candidates": res["candidates"],
            }
        elif mutate:
            match, dose_tail = res["match"], res["dose_tail"]
            name = match["drug_name"]
            if res["kind"] == "brand":
                # Formulary names usually carry the strength; only append a spoken
                # dose when the name has none (a conflict was already rejected).
                if dose_tail and not _NUM_RE.search(name):
                    name = f"{name} {dose_tail}"
            else:
                name = f"{name} {dose_tail}".strip()
                item_obj["brand_candidates"] = res["brand_candidates"]
            item_obj.setdefault("spoken_as", raw_drug)
            item_obj["drug"] = name
            item_obj["chemical_name"] = match["chemical_name"]
            item_obj["intent"] = res["kind"]
            item_obj["formulary_matched"] = True
            item_obj["resolved_drug"] = name

        updated_meds.append(item_obj)

    new_values = dict(field_values)
    new_values["medications"] = updated_meds
    return new_values, med_ambiguities


# Registry for future terminology correctors (e.g. diagnoses, investigations)
_TERMINOLOGY_CORRECTORS = [
    ("medications", correct_medications),
]


def correct_draft_fields(
    db: DBSession,
    field_values: dict,
    locked: set | None = None,
    formulary: list | None = None,
) -> tuple[dict, dict]:
    """Run all active terminology correctors on `field_values`.

    Locked (clinician-edited) fields are flagged but never rewritten.
    Pass `formulary` to avoid touching the DB (e.g. when running in a worker thread).
    """
    locked = locked or set()
    current = dict(field_values or {})
    ambiguities = {}
    for domain, fn in _TERMINOLOGY_CORRECTORS:
        current, domain_amb = fn(db, current, formulary=formulary, mutate=domain not in locked)
        if domain_amb:
            ambiguities[domain] = domain_amb
    return current, ambiguities
