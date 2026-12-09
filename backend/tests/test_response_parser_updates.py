from services import response_parser as rp

MED_FIELDS = [
    {"key": "drug", "vocab_domain": "medication"},
    {"key": "morning", "type": "boolean"}, {"key": "afternoon", "type": "boolean"},
    {"key": "evening", "type": "boolean"}, {"key": "night", "type": "boolean"},
    {"key": "duration"},
]
TEMPLATE = {"sections": [{"section_id": "s", "fields": [
    {"key": "dm", "type": "boolean", "roles": ["JUNIOR_DOCTOR"]},
    {"key": "notes", "type": "textarea", "default": "Not discussed", "roles": ["JUNIOR_DOCTOR"]},
    {"key": "investigations", "type": "checkbox_group", "options": ["ECG", "MRI"], "roles": ["JUNIOR_DOCTOR"]},
    {"key": "medications", "type": "list", "item_fields": MED_FIELDS, "roles": ["JUNIOR_DOCTOR"]},
    {"key": "vitals_only", "type": "text", "roles": ["NURSE"]},
]}]}


def _slots(freq):
    row = rp._as_object_list([{"drug": "Aspirin 75mg", "frequency": freq}], MED_FIELDS)[0]
    return {k for k in ("morning", "afternoon", "evening", "night") if row[k]}


def test_frequency_codes_map_to_exact_slots():
    assert _slots("OD") == {"morning"}
    assert _slots("BD") == {"morning", "night"}
    assert _slots("TID") == {"morning", "afternoon", "night"}
    assert _slots("QID") == {"morning", "afternoon", "evening", "night"}
    assert _slots("HS") == {"night"}


def test_once_daily_no_longer_lights_up_every_slot():
    # substring matching used to return afternoon + evening + night for this
    assert _slots("once daily") == set()
    assert _slots("SOS") == set()


def test_explicit_time_beats_the_once_daily_default():
    assert _slots("OD HS") == {"night"}
    assert _slots("OD morning") == {"morning"}


def test_indian_dose_pattern_is_understood():
    assert _slots("1-0-1") == {"morning", "night"}
    assert _slots("1-1-1") == {"morning", "afternoon", "night"}
    assert _slots("1-0-0-1") == {"morning", "night"}


def test_normalize_updates_drops_empty_default_and_unowned_values():
    out = rp.normalize_updates(
        {"dm": "", "notes": "Not discussed", "medications": [], "vitals_only": "98", "ghost": 1},
        TEMPLATE, "JUNIOR_DOCTOR")
    assert out == {}                      # nothing here is a real edit


def test_normalize_updates_coerces_and_filters_options():
    out = rp.normalize_updates(
        {"dm": "Yes", "investigations": ["ecg", "Colonoscopy"],
         "medications": [{"drug": "Aspirin 75mg", "morning": True}, {"drug": "25 mg"}]},
        TEMPLATE, "JUNIOR_DOCTOR")
    assert out["dm"] == "YES"
    assert out["investigations"] == ["ECG"]           # unknown option dropped
    assert [m["drug"] for m in out["medications"]] == ["Aspirin 75mg"]   # dose-without-drug dropped


def test_parse_updates_still_works_through_the_shared_path():
    out = rp.parse_updates('{"updated": {"dm": "no"}}', TEMPLATE, "JUNIOR_DOCTOR")
    assert out == {"dm": "NO"}
