"""One note from every recording: how a new value meets the value already there.

Every field remembers which recording (take) set it, in note.conflicts["_origins"].
When the draft brings a value for a field from a recording:

  field empty, or set by this same recording        -> the new value is applied
  same value after normalising (case, spaces, units) -> kept, nothing to do
  Sr. doctor over a Jr. doctor value, doctor fields  -> Sr. wins (hierarchy rule)
  free text (textarea)                               -> applied (the model merges)
  multi-choice and simple lists                      -> union, nothing removed
  medications                                        -> matched by drug: new drugs
                                                        added, a different dose etc.
                                                        is a conflict on that drug
  anything else from a different recording          -> CONFLICT: the field keeps
                                                        its value, both are kept as
                                                        candidates, a clinician picks

note.conflicts = {
  "_origins": {key: {"role", "take", "recording_id"}},
  "<key>" or "medications::<drug>": {
      "status": "open" | "resolved", "field": key, "row": drug or None,
      "candidates": [{"value", "role", "take", "recording_id", "at", "quote"}],
      "chosen": index | None, "typed": value | None, "by", "at"},
}
Resolved entries stay for audit. Keys starting with "_" are bookkeeping.
"""
import re
from datetime import datetime, timezone

ORIGINS = "_origins"
MED_SEP = "::"
DOSE_KEYS = ("morning", "afternoon", "evening", "night", "duration", "dose", "frequency")
_UNITS = re.compile(r"(mmhg|bpm|/min|kgs?|cms?|°?[cf]\b|%|years?|yrs?|days?)")
_YN = {"YES": True, "NO": False}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm(value):
    """Comparable form of a value: case, spacing and common units ignored."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, str):
        v = value.strip()
        if v.upper() in _YN:
            return _YN[v.upper()]
        v = _UNITS.sub("", v.lower())
        return re.sub(r"\s+", "", v)
    if isinstance(value, dict):
        if "answer" in value:
            return norm(value.get("answer"))         # Yes/No + details: the answer decides
        return {k: norm(v) for k, v in value.items() if k in DOSE_KEYS or k == "drug"}
    if isinstance(value, (list, tuple)):
        return [norm(v) for v in value]
    return value


def is_empty(value) -> bool:
    if value is None or value == "" or value == [] or value == {}:
        return True
    if isinstance(value, dict) and "answer" in value:
        return value.get("answer") is None and not (value.get("details") or "").strip()
    return False


def drug_key(row) -> str:
    name = (row.get("drug") or row.get("name") or "") if isinstance(row, dict) else str(row)
    return re.sub(r"\s+", " ", str(name).strip().lower())


def open_conflicts(conflicts: dict | None) -> dict:
    return {k: c for k, c in (conflicts or {}).items()
            if not k.startswith("_") and isinstance(c, dict) and c.get("status") == "open"}


def _candidate(value, origin: dict | None, quote: str = "") -> dict:
    o = origin or {}
    return {"value": value, "role": o.get("role"), "take": o.get("take"),
            "recording_id": o.get("recording_id"), "at": o.get("at") or _now(), "quote": quote}


def _raise(conflicts: dict, ckey: str, field: str, row, cur_value, cur_origin, new_value,
           new_origin, quote: str) -> None:
    """Open a conflict, or add/refresh a candidate on one already open."""
    c = conflicts.get(ckey)
    if not isinstance(c, dict) or c.get("status") != "open":
        c = {"status": "open", "field": field, "row": row,
             "candidates": [_candidate(cur_value, cur_origin)],
             "chosen": None, "typed": None, "by": None, "at": None,
             "history": (c or {}).get("history", []) if isinstance(c, dict) else []}
        if isinstance(conflicts.get(ckey), dict):
            # A resolved conflict re-opens: keep the earlier decision for audit.
            prev = dict(conflicts[ckey])
            prev.pop("history", None)
            c["history"] = c["history"] + [prev]
    cands = c["candidates"]
    for cand in cands:
        if new_origin and cand.get("recording_id") == new_origin.get("recording_id"):
            cand.update(_candidate(new_value, new_origin, quote))      # same take corrected itself
            break
    else:
        if not any(norm(cand.get("value")) == norm(new_value) for cand in cands):
            cands.append(_candidate(new_value, new_origin, quote))
    if len(cands) >= 2:
        conflicts[ckey] = c


def merge_value(*, key: str, field: dict, new_value, cur_value, new_origin: dict | None,
                conflicts: dict, role: str, doc_keys: set, quote: str = ""):
    """Decide what the field becomes. Returns (apply, value). Mutates `conflicts`
    (origins and conflict entries)."""
    origins = conflicts.setdefault(ORIGINS, {})
    cur_origin = origins.get(key)
    ftype = field.get("type")

    def take(value):
        if new_origin:
            origins[key] = {k: new_origin.get(k) for k in ("role", "take", "recording_id")}
        return True, value

    # While a pick is pending the field keeps its value; a new value joins the choice.
    if key in open_conflicts(conflicts) and ftype != "list":
        if new_origin:
            _raise(conflicts, key, key, None, cur_value, cur_origin, new_value, new_origin, quote)
        return False, cur_value

    if is_empty(cur_value) or not cur_origin or not new_origin:
        return take(new_value)
    if cur_origin.get("recording_id") == new_origin.get("recording_id"):
        return take(new_value)
    if norm(cur_value) == norm(new_value):
        return False, cur_value
    if (role == "senior_doctor" and cur_origin.get("role") == "junior_doctor" and key in doc_keys):
        return take(new_value)
    if ftype == "textarea":
        return take(new_value)
    if ftype == "checkbox_group" or (ftype == "list" and not field.get("item_fields")):
        cur = list(cur_value or []) if isinstance(cur_value, list) else [cur_value]
        seen = {str(norm(v)) for v in cur}
        merged = cur + [v for v in (new_value or []) if str(norm(v)) not in seen]
        return (merged != cur), merged
    if ftype == "list":                       # medications: matched by drug
        return _merge_rows(key, cur_value, new_value, cur_origin, new_origin, conflicts, quote)
    _raise(conflicts, key, key, None, cur_value, cur_origin, new_value, new_origin, quote)
    return False, cur_value


def _merge_rows(key, cur_rows, new_rows, cur_origin, new_origin, conflicts, quote):
    cur_rows = [r for r in (cur_rows or []) if isinstance(r, dict)]
    by_drug = {drug_key(r): i for i, r in enumerate(cur_rows)}
    out = list(cur_rows)
    changed = False
    for row in new_rows or []:
        if not isinstance(row, dict) or not drug_key(row):
            continue
        dk = drug_key(row)
        if dk not in by_drug:
            out.append(row)                   # a new drug is added
            by_drug[dk] = len(out) - 1
            changed = True
            continue
        cur = out[by_drug[dk]]
        if norm({k: cur.get(k) for k in DOSE_KEYS}) == norm({k: row.get(k) for k in DOSE_KEYS}):
            continue
        _raise(conflicts, f"{key}{MED_SEP}{dk}", key, dk, cur, cur_origin, row, new_origin, quote)
    # A drug missing from the later take is not removed.
    return changed, out


def resolve(note_values: dict, conflicts: dict, ckey: str, choice: int | None, typed,
            by: str | None) -> tuple[dict, str]:
    """Apply a clinician's pick. Returns (new field values, field key)."""
    c = conflicts.get(ckey)
    if not isinstance(c, dict):
        raise KeyError(ckey)
    if choice is not None:
        if not (0 <= choice < len(c.get("candidates") or [])):
            raise ValueError("No such choice")
        value = c["candidates"][choice]["value"]
    else:
        value = typed
    field = c.get("field") or ckey
    values = dict(note_values or {})
    if c.get("row"):
        rows = [dict(r) for r in (values.get(field) or []) if isinstance(r, dict)]
        for i, r in enumerate(rows):
            if drug_key(r) == c["row"]:
                rows[i] = value if isinstance(value, dict) else {**r, "drug": str(value)}
                break
        else:
            rows.append(value)
        values[field] = rows
    else:
        values[field] = value
    c.update({"status": "resolved", "chosen": choice, "typed": typed if choice is None else None,
              "by": by, "at": _now()})
    conflicts[ckey] = c
    if choice is not None and not c.get("row"):
        cand = c["candidates"][choice]
        conflicts.setdefault(ORIGINS, {})[field] = {
            "role": cand.get("role"), "take": cand.get("take"), "recording_id": cand.get("recording_id")}
    return values, field


def resolve_by_edit(conflicts: dict, field: str, values: dict, by: str | None) -> bool:
    """A clinician edited a field that had open conflicts: what they typed is
    the choice. Returns True if anything was resolved."""
    done = False
    for ckey, c in open_conflicts(conflicts).items():
        if c.get("field") != field:
            continue
        if c.get("row"):
            typed = next((r for r in (values.get(field) or [])
                          if isinstance(r, dict) and drug_key(r) == c["row"]), None)
        else:
            typed = values.get(field)
        c.update({"status": "resolved", "chosen": None, "typed": typed, "by": by,
                  "at": _now(), "how": "edited"})
        done = True
    return done
