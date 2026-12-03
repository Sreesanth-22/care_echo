import pytest

from services.response_parser import _load_json, _split_lines, _coerce, _as_object_list, parse_updates

SENIOR_TEMPLATE = {"sections": [{"fields": [
    {"key": "findings", "type": "textarea", "default": "Not discussed", "roles": ["SENIOR_DOCTOR"]},
    {"key": "investigations", "type": "checkbox_group", "options": ["ECG", "ECHO"], "roles": ["SENIOR_DOCTOR"]},
    {"key": "previous_mi", "type": "boolean", "roles": ["SENIOR_DOCTOR"]},
    {"key": "temp", "type": "text", "roles": ["NURSE"]},
]}]}

MEDICATION_ITEMS = [
    {"key": "drug", "vocab_domain": "medication"},
    {"key": "frequency"},
]

def test_does_not_split_when_the_format_itself_contains_a_comma():
    medications = {
        "force_one_per_line": True,
        "line_format": "Drug name with dosage, Frequency",
    }

    result = _split_lines(["Sorbitrate 10mg, OD"], medications)

    assert result == ["Sorbitrate 10mg, OD"]

def test_recovers_json_wrapped_in_prose_or_markdown_fences():
    raw = 'Here is the note:\n```json\n{"diagnosis": "Unstable angina"}\n```\nHope that helps.'

    result = _load_json(raw)

    assert result == {"diagnosis": "Unstable angina"}

def test_raises_when_the_response_contains_no_json_at_all():
    with pytest.raises(RuntimeError, match="Could not read the generated note"):
      _load_json("I could not find any clinical information in this conversation.")

def test_missing_value_falls_back_to_the_field_default_before_any_type_logic_runs():
    field = {"type": "textarea", "default": "Not discussed"}

    result = _coerce(None, field)

    assert result == "Not discussed"


def test_drops_a_medication_row_whose_drug_is_only_a_number():
    value = [
        {"drug": "Dolo", "frequency": "M"},
        {"drug": "200", "frequency": "M"},
        {"drug": "25 mg", "frequency": ""},
    ]

    result = _as_object_list(value, MEDICATION_ITEMS)

    assert result == [{"drug": "Dolo", "frequency": "M"}]


def test_keeps_a_drug_left_in_tamil_script_for_the_doctor_to_see():
    result = _as_object_list([{"drug": "டோலோ", "frequency": "M"}], MEDICATION_ITEMS)

    assert result == [{"drug": "டோலோ", "frequency": "M"}]


def test_drops_a_medication_row_with_a_frequency_but_no_drug():
    result = _as_object_list([{"drug": "", "frequency": "OD"}], MEDICATION_ITEMS)

    assert result == []


def test_keeps_a_named_drug_with_its_strength():
    result = _as_object_list([{"drug": "Sorbitrate 10mg", "frequency": "OD"}], MEDICATION_ITEMS)

    assert result == [{"drug": "Sorbitrate 10mg", "frequency": "OD"}]


NEW_MEDICATION_ITEMS = [
    {"key": "drug", "vocab_domain": "medication"},
    {"key": "morning", "type": "boolean"},
    {"key": "afternoon", "type": "boolean"},
    {"key": "evening", "type": "boolean"},
    {"key": "night", "type": "boolean"},
    {"key": "duration"},
]


def test_parses_timing_checkboxes_and_duration():
    value = [
        {
            "drug": "Aspirin 75mg",
            "morning": True,
            "afternoon": False,
            "evening": False,
            "night": True,
            "duration": "5 days",
        },
        {
            "drug": "Pan 40mg",
            "morning": "true",
            "duration": "10 days",
        },
        {
            "drug": "Paracetamol 650mg",
            # No timing specified: all keep false/empty
        },
    ]

    result = _as_object_list(value, NEW_MEDICATION_ITEMS)

    assert result == [
        {
            "drug": "Aspirin 75mg",
            "morning": True,
            "afternoon": False,
            "evening": False,
            "night": True,
            "duration": "5 days",
        },
        {
            "drug": "Pan 40mg",
            "morning": True,
            "afternoon": False,
            "evening": False,
            "night": False,
            "duration": "10 days",
        },
        {
            "drug": "Paracetamol 650mg",
            "morning": False,
            "afternoon": False,
            "evening": False,
            "night": False,
            "duration": "",
        },
    ]


def test_updates_returns_only_the_fields_the_model_changed():
    raw = '{"updated": {"findings": "Chest clear. Radiates to left arm.", "previous_mi": "yes"}}'

    result = parse_updates(raw, SENIOR_TEMPLATE, "SENIOR_DOCTOR")

    assert result == {"findings": "Chest clear. Radiates to left arm.", "previous_mi": "YES"}


def test_updates_never_fills_defaults_for_fields_the_model_left_out():
    result = parse_updates('{"updated": {}}', SENIOR_TEMPLATE, "SENIOR_DOCTOR")

    assert result == {}


def test_updates_ignores_an_empty_value_instead_of_clearing_the_field():
    raw = '{"updated": {"findings": "", "investigations": [], "previous_mi": null}}'

    assert parse_updates(raw, SENIOR_TEMPLATE, "SENIOR_DOCTOR") == {}


def test_updates_ignores_unknown_and_not_owned_keys():
    raw = '{"updated": {"temp": "99", "made_up": "x", "findings": "Clear"}}'

    assert parse_updates(raw, SENIOR_TEMPLATE, "SENIOR_DOCTOR") == {"findings": "Clear"}


def test_updates_drops_a_checkbox_value_when_no_option_is_recognised():
    raw = '{"updated": {"investigations": ["PET scan"]}}'

    assert parse_updates(raw, SENIOR_TEMPLATE, "SENIOR_DOCTOR") == {}


def test_updates_treats_a_response_without_an_updated_object_as_no_change():
    assert parse_updates('{"findings": "Clear"}', SENIOR_TEMPLATE, "SENIOR_DOCTOR") == {}
