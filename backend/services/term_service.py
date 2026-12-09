"""Correction layer: find medical terms in the form's free text.

Rule-based, no AI. After each draft, the complaint, findings, diagnosis and
tests fields are scanned against the department's list, data/terms/<department>.json
(neurology.json, nephrology.json). A department with no list gets no chips:

  matched    the text says a known term or one of its aliases exactly: green chip
  ambiguous  the text is close to one or more terms (spelling or sound-alike),
             or an alias belongs to several terms: amber chip with a dropdown
  confirmed  a clinician picked a term for this wording on this visit
  kept       a clinician chose to keep the wording as said

The text itself is never rewritten. Picks are stored per note in
note.term_picks as {field_key: {span_key: {"term_id": ..., "keep": bool}}}.
"""

import json
import logging
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import jellyfish
from rapidfuzz import fuzz, process

logger = logging.getLogger(__name__)

TERMS_DIR = Path(__file__).resolve().parent.parent / "data" / "terms"
DEFAULT_DEPARTMENT = "neurology"

# Fields that hold clinical free text or test names, in any template.
TERM_FIELDS = (
    # Neurology
    "present_complaints", "findings", "provisional_diagnosis", "other_history_specify",
    "new_complaints_diagnosis", "signs_and_symptoms", "admission_reason", "tests",
    # Nephrology
    "complaints", "history_present_illness", "past_personal_history", "diagnosis",
    "investigations_other", "present_condition", "investigation", "review_investigation",
)


def department_of(template: dict | None) -> str:
    """'nephrology' for a Nephrology template; neurology when the template does not say."""
    dept = str((template or {}).get("department") or DEFAULT_DEPARTMENT)
    return re.sub(r"[^a-z0-9_]+", "_", dept.strip().lower()) or DEFAULT_DEPARTMENT


def has_terms(department: str = DEFAULT_DEPARTMENT) -> bool:
    return (TERMS_DIR / f"{department}.json").is_file()

MAX_WORDS = 6
FUZZY_CUTOFF = 85          # rapidfuzz ratio, 0-100
MIN_FUZZY_CHARS = 5
MAX_CANDIDATES = 5
_NEGATIONS = {"no", "not", "denie", "denied", "deny", "without", "nil", "negative", "absent", "never"}
_STOP = {
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with", "by", "from", "is", "was",
    "are", "has", "had", "have", "he", "she", "his", "her", "patient", "since", "for", "day", "week",
    "month", "year", "left", "right", "both", "side", "after", "before", "when", "also", "only",
}
_WORD_RE = re.compile(r"[\w஀-௿/]+", re.UNICODE)


def _norm_token(tok: str) -> str:
    tok = unicodedata.normalize("NFC", tok.lower())
    # Plurals and verb -s so "headaches"/"fits" match "headache"/"fit".
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss") and tok.isascii():
        tok = tok[:-1]
    return tok


def _tokens(text: str) -> list[tuple[str, int, int]]:
    """(normalised token, start, end) for each word; apostrophes dropped, hyphens split.
    Offsets point into the text as given, so a chip can show the exact words."""
    out = []
    for m in _WORD_RE.finditer(text or ""):
        tok = m.group().replace("’", "").replace("'", "")
        if tok:
            out.append((_norm_token(tok), m.start(), m.end()))
    return out


def norm_phrase(text: str) -> str:
    return " ".join(t for t, _, _ in _tokens(text))


@lru_cache(maxsize=8)
def _index(department: str = DEFAULT_DEPARTMENT):
    path = TERMS_DIR / f"{department}.json"
    if not path.is_file():
        return {}, {}, {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    terms = {t["id"]: t for t in data["terms"]}
    surfaces: dict[str, set[str]] = {}
    for t in data["terms"]:
        for s in [t["term"], *t.get("aliases", [])]:
            key = norm_phrase(s)
            if key:
                surfaces.setdefault(key, set()).add(t["id"])
    by_len: dict[int, list[str]] = {}
    for s in surfaces:
        by_len.setdefault(len(s.split()), []).append(s)
    phon = {}
    for s in surfaces:
        if s.isascii() and len(s) >= 7:
            phon.setdefault(jellyfish.metaphone(s), []).append(s)
    return terms, surfaces, by_len, phon


def reload_terms():
    _index.cache_clear()


def term_ids(department: str = DEFAULT_DEPARTMENT) -> set[str]:
    return set(_index(department)[0])


def _cand(tid: str, department: str = DEFAULT_DEPARTMENT) -> dict:
    t = _index(department)[0][tid]
    return {"term_id": tid, "term": t["term"], "category": t["category"]}


def _fuzzy(window: str, n: int, department: str = DEFAULT_DEPARTMENT) -> list[str]:
    """Term ids close to this window in spelling or sound, best first."""
    _, surfaces, by_len, phon = _index(department)
    if not window.isascii() or len(window.replace(" ", "")) < MIN_FUZZY_CHARS or any(c.isdigit() for c in window):
        return []
    pool = by_len.get(n, [])
    hits = process.extract(window, pool, scorer=fuzz.ratio, score_cutoff=FUZZY_CUTOFF, limit=10)
    ids: list[str] = []
    for surface, _score, _ in hits:
        for tid in sorted(surfaces[surface]):
            if tid not in ids:
                ids.append(tid)
    code = jellyfish.metaphone(window)
    # Sound-alike only counts when the spelling is not far off either, or common
    # words ("feeling" / "falling") would raise questions nobody needs.
    if len(window) >= 7 and len(code) >= 4:
        for surface in phon.get(code, ()):
            if fuzz.ratio(window, surface) >= 75:
                for tid in sorted(surfaces[surface]):
                    if tid not in ids:
                        ids.append(tid)
    return ids[:MAX_CANDIDATES]


def find_terms(text: str, department: str = DEFAULT_DEPARTMENT) -> list[dict]:
    """Chips for one piece of text, in reading order, longest match first."""
    _, surfaces, _, _ = _index(department)
    toks = _tokens(text)
    chips, i = [], 0
    while i < len(toks):
        found = None
        for n in range(min(MAX_WORDS, len(toks) - i), 0, -1):
            window = " ".join(t for t, _, _ in toks[i:i + n])
            if window in surfaces:
                ids = sorted(surfaces[window])
                found = (n, window, ids, "matched" if len(ids) == 1 else "ambiguous")
                break
        if found is None:
            for n in range(min(2, len(toks) - i), 0, -1):
                words = [t for t, _, _ in toks[i:i + n]]
                if any(w in _STOP or w in _NEGATIONS for w in words):
                    continue
                window = " ".join(words)
                ids = _fuzzy(window, n, department)
                if ids:
                    found = (n, window, ids, "ambiguous")
                    break
        if found is None:
            i += 1
            continue
        n, key, ids, status = found
        start, end = toks[i][1], toks[i + n - 1][2]
        before = {t for t, _, _ in toks[max(0, i - 3):i]}
        chip = {
            "span": text[start:end], "key": key, "start": start, "end": end,
            "status": status, "negated": bool(before & _NEGATIONS),
            "candidates": [_cand(t, department) for t in ids],
        }
        if status == "matched":
            chip.update(_cand(ids[0], department))
        chips.append(chip)
        i += n
    return chips


def _apply_pick(chip: dict, pick: dict | None, department: str = DEFAULT_DEPARTMENT) -> dict:
    if not pick:
        return chip
    if pick.get("keep"):
        return {**chip, "status": "kept", "term_id": None, "term": None, "category": None}
    tid = pick.get("term_id")
    if tid in _index(department)[0]:
        return {**chip, "status": "confirmed", **_cand(tid, department)}
    return chip


def chips_for_values(field_values: dict, template: dict | None, picks: dict | None = None) -> dict:
    """{field_key: [chip, ...]} for every term field this template has."""
    if not template:
        return {}
    department = department_of(template)
    if not has_terms(department):
        return {}
    keys = {f["key"] for s in template.get("sections", []) for f in s.get("fields", [])}
    picks = picks or {}
    out = {}
    for key in TERM_FIELDS:
        if key not in keys:
            continue
        value = (field_values or {}).get(key)
        field_picks = picks.get(key) or {}
        chips = []
        if isinstance(value, list):
            for idx, item in enumerate(value):
                text = item.get("name") or item.get("test") if isinstance(item, dict) else item
                for c in find_terms(str(text or ""), department):
                    chips.append(_apply_pick({**c, "item": idx}, field_picks.get(c["key"]), department))
        elif isinstance(value, str) and value.strip():
            chips = [_apply_pick(c, field_picks.get(c["key"]), department) for c in find_terms(value, department)]
        if chips:
            out[key] = chips
    return out


def unresolved(chips_by_field: dict) -> list[tuple[str, dict]]:
    return [(k, c) for k, chips in chips_by_field.items() for c in chips if c["status"] == "ambiguous"]
