import copy
import json
import re
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent.parent / "data" / "templates"
VALID_TYPES = {"text", "textarea", "list", "boolean", "boolean_with_date", "boolean_with_text", "checkbox_group", "radio_group"}

# Every department uses the same reassessment form, kept in one file
# (reassessment_opd.json). Sessions and notes still name it per department,
# "<department>_reassessment_opd", so that two departments' reassessments of
# one patient on one day stay separate notes and existing rows keep working.
# The department's name and consultant come from its initial assessment.
# A department may instead reuse its initial form for reassessment (ENT).
REASSESSMENT_TEMPLATE = "reassessment_opd"
_DEPT_REASSESSMENT = re.compile(r"^([a-z0-9_]+?)_reassessment_opd$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]+$")

_cache = {}


def load_template(template_id: str) -> dict:
    match = _DEPT_REASSESSMENT.match(str(template_id or ""))
    if match:
        return _department_reassessment(template_id, match.group(1))
    return _load_file(template_id)


def _load_file(template_id: str) -> dict | None:
    if not template_id or not _SAFE_ID.match(str(template_id)):
        return None
    file_path = TEMPLATES_DIR / f"{template_id}.json"
    if not file_path.exists():
        return None

    stamp = file_path.stat().st_mtime
    cached = _cache.get(template_id)
    if cached and cached[0] == stamp:
        return cached[1]

    with open(file_path, "r", encoding="utf-8") as f:
        template = json.load(f)

    _validate(template)
    _cache[template_id] = (stamp, template)
    return template


def _department_reassessment(template_id: str, department_id: str) -> dict | None:
    """The shared reassessment form, titled and signed for one department.

    A department whose paper form is the same for both visits (ENT) says so
    with "reassessment_form": "same_as_initial" in its initial assessment, and
    gets that form instead."""
    initial = _load_file(f"{department_id}_initial_assessment")
    if initial is None:
        return None
    own_form = initial.get("reassessment_form") == "same_as_initial"
    base_id = f"{department_id}_initial_assessment" if own_form else REASSESSMENT_TEMPLATE
    base = initial if own_form else _load_file(REASSESSMENT_TEMPLATE)
    if base is None:
        return None

    stamp = (_cache[base_id][0], _cache[f"{department_id}_initial_assessment"][0])
    cached = _cache.get(template_id)
    if cached and cached[0] == stamp:
        return cached[1]

    department = initial.get("department") or department_id.replace("_", " ").title()
    template = copy.deepcopy(base)
    template.pop("description", None)
    template.pop("reassessment_form", None)
    template["template_id"] = template_id
    template["display_name"] = (f"Reassessment Record - {department}" if own_form
                                else f"{base.get('display_name', 'Re-Assessment Record - OPD')} {department}")
    template["department"] = department
    if initial.get("consultant"):
        template["consultant"] = initial["consultant"]
    _cache[template_id] = (stamp, template)
    return template


def is_reassessment(template_id: str) -> bool:
    return template_id == REASSESSMENT_TEMPLATE or bool(_DEPT_REASSESSMENT.match(str(template_id or "")))


def _validate(template: dict):
    seen_keys = set()
    for field in iter_fields(template):
        if "key" not in field or "type" not in field:
            raise ValueError(f"Field missing 'key' or 'type': {field}")
        if field["type"] not in VALID_TYPES:
            raise ValueError(f"Unknown field type: {field['type']}")
        if field["key"] in seen_keys:
            raise ValueError(f"Duplicate field key: {field['key']}")
        if field["type"] in ("checkbox_group", "radio_group") and "options" not in field:
            raise ValueError(f"Field '{field['key']}' is {field['type']} but missing 'options'")
        seen_keys.add(field["key"])

def iter_fields(template: dict) -> list:
    fields = []
    for section in template["sections"]:
        for field in section["fields"]:
            fields.append(field)
    return fields

def fields_for_role(template: dict, role: str) -> list:
    result = []
    for field in iter_fields(template):
        if "roles" not in field or role in field["roles"]:
            result.append(field)
    return result
