import json
import os
from pathlib import Path

TEMPLATES_DIR = Path(__file__).parent.parent / "data" / "templates"
VALID_TYPES = {"text", "textarea", "list", "boolean", "boolean_with_date", "boolean_with_text", "checkbox_group", "radio_group"}

_cache = {}
TEMPLATE_ALIASES = {
    "cardiology_initial_assessment": "neurology_initial_assessment",
}


def load_template(template_id: str) -> dict:
    resolved_id = TEMPLATE_ALIASES.get(template_id, template_id)
    file_path = TEMPLATES_DIR / f"{resolved_id}.json"
    if not file_path.exists():
        return None

    stamp = file_path.stat().st_mtime
    cached = _cache.get(resolved_id)
    if cached and cached[0] == stamp:
        return cached[1]
    
    with open(file_path, "r", encoding="utf-8") as f:        
            template = json.load(f)

    _validate(template)
    _cache[resolved_id] = (stamp, template)
    return template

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