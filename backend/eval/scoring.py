"""Score a finished draft (the note's field_values) against a case's expected values.

Each expected field scores 0..1. A field the case does not expect, and does not
list as optional, should stay empty: filling it counts as a hallucination
(this is how "silence is never No" is checked).
"""

import re

_EMPTY_TEXT = {"", "not discussed", "none", "nil", "n/a", "na", "null", "not mentioned"}
_TIMINGS = ("morning", "afternoon", "evening", "night")


def _low(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _numbers(v) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?", str(v or ""))


def _any_in(alts, text: str) -> bool:
    return any(_low(a) in text for a in alts)


def is_empty(value, field: dict) -> bool:
    t = field.get("type")
    if value is None:
        return True
    if t == "boolean":
        return value is None
    if t == "boolean_with_text":
        if not isinstance(value, dict):
            return True
        return value.get("answer") is None and _low(value.get("details")) in _EMPTY_TEXT
    if isinstance(value, (list, tuple, set)):
        return all(is_empty(v, {}) for v in value)
    if isinstance(value, dict):
        return all(is_empty(v, {}) for v in value.values())
    if isinstance(value, bool):
        return False
    return _low(value) in _EMPTY_TEXT or _low(value) == _low(field.get("default"))


def _as_text(value) -> str:
    if isinstance(value, list):
        return " ".join(_as_text(v) for v in value)
    if isinstance(value, dict):
        return " ".join(_as_text(v) for v in value.values())
    return _low(value)


def _mentions(groups, text: str) -> tuple[float, list[str]]:
    missing = [g[0] for g in groups if not _any_in(g, text)]
    return (len(groups) - len(missing)) / max(1, len(groups)), missing


def _score_meds(expected: list, actual) -> tuple[float, list[str], int]:
    """Per expected drug: name 50%, strength/timing/duration share the rest.
    Returns (score, notes, extra drugs)."""
    rows = [r for r in (actual or []) if isinstance(r, dict) and _low(r.get("drug"))]
    used, notes, total = set(), [], 0.0
    for exp in expected:
        idx = next((i for i, r in enumerate(rows) if i not in used and _any_in(exp["drug"], _low(r.get("drug")))), None)
        if idx is None:
            notes.append(f"missing drug {exp['drug'][0]}")
            continue
        used.add(idx)
        row = rows[idx]
        parts, got = [], []
        if exp.get("strength"):
            parts.append(1)
            ok = exp["strength"] in _numbers(row.get("drug"))
            got.append(ok)
            if not ok:
                notes.append(f"{exp['drug'][0]}: strength not {exp['strength']} ({row.get('drug')})")
        timing_ok = all(bool(row.get(t)) == bool(exp.get(t, False)) for t in _TIMINGS)
        parts.append(1)
        got.append(timing_ok)
        if not timing_ok:
            notes.append(f"{exp['drug'][0]}: timing " + "".join("MAEN"[i] if row.get(t) else "-" for i, t in enumerate(_TIMINGS)))
        if "duration" in exp:
            parts.append(1)
            ok = _any_in(exp["duration"], _low(row.get("duration")))
            got.append(ok)
            if not ok:
                notes.append(f"{exp['drug'][0]}: duration {row.get('duration')!r}")
        total += 0.5 + 0.5 * sum(got) / len(parts)
    extra = [r.get("drug") for i, r in enumerate(rows) if i not in used]
    notes += [f"extra drug {d}" for d in extra]
    return total / max(1, len(expected)), notes, len(extra)


def _score_list(expected: list, actual) -> tuple[float, list[str], int]:
    items = [_low(a) for a in (actual or []) if _low(a)]
    used, hits, notes = set(), 0, []
    for alts in expected:
        idx = next((i for i, a in enumerate(items) if i not in used and _any_in(alts, a)), None)
        if idx is None:
            notes.append(f"missing {alts[0]}")
        else:
            used.add(idx)
            hits += 1
    extra = [a for i, a in enumerate(items) if i not in used]
    notes += [f"extra {a}" for a in extra]
    return hits / max(1, len(expected)), notes, len(extra)


def score_field(exp, value, field: dict) -> tuple[float, list[str], int]:
    t = field.get("type")
    if is_empty(value, field):
        return 0.0, ["missing"], 0
    if t == "boolean":
        return (1.0, [], 0) if value is exp else (0.0, [f"got {value}"], 0)
    if t == "boolean_with_text":
        ok = value.get("answer") is exp.get("answer")
        notes = [] if ok else [f"answer {value.get('answer')}"]
        if exp.get("details_mentions"):
            s, missing = _mentions(exp["details_mentions"], _low(value.get("details")))
            notes += [f"details missing {m}" for m in missing]
            return (0.5 * ok + 0.5 * s), notes, 0
        return float(ok), notes, 0
    if t == "checkbox_group":
        got = {_low(v) for v in (value or [])}
        want = {_low(v) for v in exp}
        hits = len(got & want)
        extra = len(got - want)
        notes = [f"missing {m}" for m in sorted(want - got)] + [f"extra {e}" for e in sorted(got - want)]
        return hits / max(1, len(want)), notes, extra
    if t == "radio_group":
        return (1.0, [], 0) if _low(value) == _low(exp) else (0.0, [f"got {value}"], 0)
    if t == "list" and field.get("item_fields"):
        return _score_meds(exp, value)
    if t == "list":
        return _score_list(exp, value)
    if isinstance(exp, dict) and "mentions" in exp:
        s, missing = _mentions(exp["mentions"], _as_text(value))
        return s, [f"missing {m}" for m in missing], 0
    if isinstance(exp, list):  # alternatives for a short text value
        return (1.0, [], 0) if _any_in(exp, _low(value)) else (0.0, [f"got {value!r}"], 0)
    # Plain value (vitals): the numbers must match.
    ok = _numbers(value) == _numbers(exp) if _numbers(exp) else _low(value) == _low(exp)
    return (1.0, [], 0) if ok else (0.0, [f"got {value!r}"], 0)


def score_case(case: dict, field_values: dict, fields: dict, roles_present: set) -> dict:
    """fields: key -> template field, for every field the case's roles can fill."""
    expected = case.get("expected", {})
    optional = set(case.get("optional", []))
    per_field, hallucinated, extras = {}, [], 0
    for key, field in fields.items():
        value = field_values.get(key)
        if key in expected:
            s, notes, extra = score_field(expected[key], value, field)
            extras += extra
            per_field[key] = {"score": round(s, 3), "notes": notes, "value": value}
        elif key not in optional and not is_empty(value, field):
            hallucinated.append(key)
            per_field[key] = {"score": None, "notes": ["not in the conversation"], "value": value}
    scores = [f["score"] for f in per_field.values() if f["score"] is not None]
    med = per_field.get("medications", {}).get("score")
    return {
        "accuracy": round(sum(scores) / max(1, len(scores)), 3),
        "fields_expected": len(scores),
        "fields_exact": sum(1 for s in scores if s >= 0.999),
        "hallucinated_fields": hallucinated,
        "extra_items": extras,
        "medication_score": med,
        "fields": per_field,
    }
