import re
import json
import logging
from services import template_service

logger = logging.getLogger(__name__)


def parse(raw_text: str, template: dict, role: str) -> dict:
    data = _load_json(raw_text)
    fields = template_service.fields_for_role(template, role)
    return {field["key"]: _coerce(data.get(field["key"]), field) for field in fields}

def parse_updates(raw_text: str, template: dict, role: str) -> dict:
    """Senior flow: the model returns {"updated": {key: value}} — only the fields
    it changed. Absent keys are untouched, so this returns only the keys that
    carry a real change, never a field default.

    parse() fills every field of the role; doing that here would blank the
    junior's data with "Not discussed" for everything the senior did not mention.
    """
    data = _load_json(raw_text)
    updated = data.get("updated")
    if not isinstance(updated, dict):
        logger.warning(f"Senior response has no 'updated' object: {raw_text[:200]!r}")
        return {}

    return normalize_updates(updated, template, role)


def normalize_updates(updated: dict, template: dict, role: str) -> dict:
    """Validate and coerce {field_key: raw_value} from the model against the template.

    Shared by the legacy senior flow (`parse_updates`) and the live draft, so both
    enforce the same rules: unknown / not-owned keys are dropped, empty values and
    bare defaults are not edits, options are matched, rows get fixed keys.
    """
    owned = {f["key"]: f for f in template_service.fields_for_role(template, role)}
    result = {}

    for key, value in updated.items():
        field = owned.get(key)
        if field is None:
            logger.warning(f"Ignored update for unknown or not-owned field: {key!r}")
            continue
        if _is_empty(value):
            continue   # an empty value is not an edit; clearing a field is a hand edit

        coerced = _coerce(value, field)
        if _is_empty(coerced) or ("default" in field and coerced == field["default"]):
            continue   # coercion dropped everything (e.g. unrecognised options)

        result[key] = coerced

    return result


def _split_lines(items: list, field: dict) -> list:
    """Split comma-joined items, but only when the field's own format has no comma.

    'Test name'                        -> comma separates items, so split
    'Drug name with dosage, Frequency' -> comma is part of the format, never split
    """
    if not field.get("force_one_per_line"):
        return items

    if "," in field.get("line_format", ","):
        return items

    return [part.strip() for item in items for part in item.split(",") if part.strip()]

def _load_json(raw_text: str) -> dict:
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        pass

    start = raw_text.find("{")
    end = raw_text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(raw_text[start:end + 1])
        except json.JSONDecodeError:
            pass

    logger.error(f"LLM did not return valid JSON: {raw_text[:300]!r}")
    raise RuntimeError("Could not read the generated note")


def _coerce(value, field: dict):
    field_type = field["type"]

    if _is_empty(value):
        return _default(field)

    if field_type in ("text", "textarea"):
        return _as_text(value) or _default(field)

    if field_type == "list":
        if field.get("item_fields"):
            return _as_object_list(value, field["item_fields"])
        return _split_lines(_as_list(value), field)

    if field_type == "boolean":
        return _as_answer(value)

    if field_type == "boolean_with_date":
        return _as_answer_with(value, "date")

    if field_type == "boolean_with_text":
        return _as_answer_with(value, "text")

    if field_type == "checkbox_group":
        return _match_options(_as_list(value), field.get("options", []))

    if field_type == "radio_group":
        matched = _match_options([_as_text(value)], field.get("options", []))
        return matched[0] if matched else _default(field)

    return value


def _default(field: dict):
    if "default" in field:
        return field["default"]
    return [] if field["type"] in ("list", "checkbox_group") else None


def _is_empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if isinstance(value, (list, dict)) and not value:
        return True
    return False


def _as_text(value) -> str:
    if isinstance(value, list):
        return "; ".join(str(v).strip() for v in value if str(v).strip())
    if isinstance(value, dict):
        return ", ".join(f"{k}: {v}" for k, v in value.items() if v)
    return str(value).strip()


def _as_list(value) -> list:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(value).strip()]


def _as_answer(value):
    text = str(value).strip().upper()
    if text in ("YES", "TRUE", "Y"):
        return "YES"
    if text in ("NO", "FALSE", "N"):
        return "NO"
    if text in ("", "NULL", "NONE", "UNKNOWN", "N/A", "NA", "NOT DISCUSSED", "NOT MENTIONED"):
        return None   # the model's way of saying "not stated": no answer, nothing to warn about
    logger.warning(f"Unreadable YES/NO value: {value!r}")
    return None


def _as_answer_with(value, extra_key: str):
    if isinstance(value, dict):
        answer = _as_answer(value.get("answer")) if "answer" in value else None
        extra = value.get(extra_key) or ""
        return {"answer": answer, extra_key: str(extra).strip()}

    answer = _as_answer(value)
    return {"answer": answer, extra_key: ""} if answer else None


def _match_options(candidates: list, options: list) -> list:
    if not options:
        return [c for c in candidates if c]

    lookup = {_key(option): option for option in options}
    matched = []

    for candidate in candidates:
        key = _key(candidate)
        if key not in lookup:
            logger.warning(f"Dropped unrecognised option: {candidate!r}")
            continue
        if lookup[key] not in matched:
            matched.append(lookup[key])

    return matched

# IN   value = [{"drug": "Sorbitrate 10mg", "frequency": "OD"}, "Ecospin 75mg"]
#      item_fields = [{"key": "drug"}, {"key": "frequency"}]

# OUT  [{"drug": "Sorbitrate 10mg", "frequency": "OD"},
#       {"drug": "Ecospin 75mg",    "frequency": ""}]
def _as_object_list(value, item_fields: list) -> list:
    """Rows with a fixed set of keys. A bare string lands in the first key."""
    keys = [f["key"] for f in item_fields]
    # The sub-field that names the item (the drug), when the template marks one.
    name_key = next((f["key"] for f in item_fields if f.get("vocab_domain")), None)
    rows = value if isinstance(value, list) else [value]
    out = []

    for row in rows:
        if isinstance(row, dict):
            built = {}
            freq_slots = _slots_from_frequency(str(row.get("frequency") or ""))
            for f in item_fields:
                k = f["key"]
                if f.get("type") == "boolean":
                    v = row.get(k)
                    val = True if v in (True, "true", "True", "1", 1) else False
                    if not val and k in freq_slots:
                        val = True
                    built[k] = val
                else:
                    built[k] = str(row.get(k) or "").strip()
        else:
            built = {f["key"]: (False if f.get("type") == "boolean" else "") for f in item_fields}
            built[keys[0]] = str(row).strip()

        if not any(built.values()):
            continue

        # A "name" that is only a number and a unit ("200", "25 mg") is a dose
        # that lost its drug, not a drug. The prompt asks the model not to emit
        # one; this makes sure.
        if name_key and not _has_name(built[name_key]):
            logger.warning(f"Dropped row with no name in {name_key!r}: {built!r}")
            continue

        out.append(built)

    return out

# Frequency -> dose slots. Whole tokens only: substring tests turned "once daily"
# into afternoon + evening + night because it contains an A, an E and an N.
_CODE_SLOTS = {
    "OD": ("morning",), "QD": ("morning",),
    "BD": ("morning", "night"), "BID": ("morning", "night"),
    "TID": ("morning", "afternoon", "night"), "TDS": ("morning", "afternoon", "night"),
    "QID": ("morning", "afternoon", "evening", "night"),
    "QDS": ("morning", "afternoon", "evening", "night"),
}
_ONCE_DAILY = {"OD", "QD"}
_WORD_SLOTS = {
    "MANE": "morning", "MORNING": "morning",
    "NOON": "afternoon", "AFTERNOON": "afternoon",
    "EVENING": "evening",
    "NIGHT": "night", "HS": "night", "NOCTE": "night", "BEDTIME": "night",
}
_PATTERN_RE = re.compile(r"\b(\d)\s*-\s*(\d)\s*-\s*(\d)(?:\s*-\s*(\d))?\b")


def _slots_from_frequency(freq: str) -> set:
    """{"morning", "night"} for "BD" or "1-0-1"; empty for anything unrecognised."""
    text = (freq or "").upper()
    if not text.strip():
        return set()

    slots = set()
    for m in _PATTERN_RE.finditer(text):
        digits = [int(g) for g in m.groups() if g is not None]
        names = ("morning", "afternoon", "night") if len(digits) == 3 else (
            "morning", "afternoon", "evening", "night")
        slots.update(n for n, d in zip(names, digits) if d)

    tokens = re.findall(r"[A-Z]+", text)
    code_slots = set()
    for tok in tokens:
        code_slots.update(_CODE_SLOTS.get(tok, ()))
    word_slots = {_WORD_SLOTS[t] for t in tokens if t in _WORD_SLOTS}

    # "OD HS" / "once daily at night": an explicit time replaces the once-daily default.
    if word_slots and tokens and set(tokens) & _ONCE_DAILY and not (
        set(tokens) & (set(_CODE_SLOTS) - _ONCE_DAILY)
    ):
        code_slots = set()
    return slots | code_slots | word_slots


_UNIT_WORDS = {"mg", "mcg", "g", "gm", "ml", "iu", "unit", "units"}


def _has_name(text: str) -> bool:
    """True if `text` holds a word that is not just a unit. "25 mg" has none;
    "Sorbitrate 10mg" has one. Letters in any script count, so a name the model
    left in Tamil is kept for the doctor to see rather than silently dropped."""
    words = re.findall(r"[^\W\d_]+", text)
    return any(w.lower() not in _UNIT_WORDS for w in words)


def _key(value) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).lower())