from datetime import date
from types import SimpleNamespace

from services import (
    prompt_builder,
    soniox_config,
    speaker_service,
    verification_service,
    review_report_service,
)
from services.token_parser import TokenParser


def test_prompts_enforce_drug_guardrail_and_sec3_gate():
    assert "Enumit" in prompt_builder.DOCTOR_RULES
    assert "இருக்கா" in prompt_builder.DOCTOR_RULES
    assert "stays indoors" in prompt_builder.DOCTOR_RULES
    assert "Enumit" in prompt_builder.SENIOR_RULES
    assert "இருக்கா" in prompt_builder.SENIOR_RULES
    assert "Enumit" in prompt_builder.NORMALIZED_NOTE_SYSTEM
    assert "FR-44" in prompt_builder.FORM_DATA_SYSTEM


def test_soniox_configs_enable_speaker_diarization():
    rt = soniox_config.build_realtime_config()
    batch = soniox_config.build_batch_config()
    assert rt.enable_speaker_diarization is True
    assert batch.enable_speaker_diarization is True


def test_token_parser_tracks_speaker_id():
    parser = TokenParser()
    parser.feed(SimpleNamespace(text="அவருக்கு நெஞ்சு வலி.", translation_status="original", speaker="2", is_final=True))
    parser.feed(SimpleNamespace(text="He has chest pain.", translation_status="translation", speaker="2", is_final=True))
    res = parser.feed(SimpleNamespace(text="<end>", translation_status=None, is_final=True))
    assert res["speaker"] == "2"
    assert res["original"] == "அவருக்கு நெஞ்சு வலி."
    assert res["translated"] == "He has chest pain."


def test_speaker_service_tags_doctor_patient_attendant_and_staff():
    lines = [
        {"speaker": "1", "original": "Do you have chest pain?", "translated": "Do you have chest pain?"},
        {"speaker": "2", "original": "I have pain for 2 days.", "translated": "I have pain for 2 days."},
        {"speaker": "3", "original": "அவருக்கு சுகர் இருக்கு.", "translated": "He has sugar."},
        {"speaker": "4", "original": "Next patient OPD token 12.", "translated": "Next patient OPD token 12."},
    ]
    roles = speaker_service.classify_speaker_roles(lines)
    assert roles["1"] == "Doctor"
    assert roles["2"] == "Patient"
    assert roles["3"] == "Attendant"
    assert roles["4"] == "Staff/Background"

    formatted = speaker_service.format_diarized_transcript(lines)
    assert "[Speaker 3 / Attendant]" in formatted
    assert "[Speaker 4 / Staff/Background]" in formatted

    display = speaker_service.format_display_lines(lines, "translated")
    assert "Speaker 1: Do you have chest pain?" in display
    assert "Speaker 2: I have pain for 2 days." in display


def test_verification_service_flags_missing_procedure_exam_and_duration():
    source = (
        "Performed auscultation of chest. Advised nerve block for pain. "
        "Continue tablet for 10-day course."
    )
    field_values = {
        "findings": "Normal heart sounds",
        "other_instructions": "Rest well",
        "medications": [{"drug": "Tab Enumit", "morning": True, "afternoon": False, "evening": False, "night": False, "duration": ""}],
    }
    warnings = verification_service.verify_populated_fields(source, field_values)
    categories = {w["category"] for w in warnings}
    assert "procedure" in categories
    assert "clinical_exam" in categories
    assert "duration_only_rx" in categories


def test_review_report_service_resolves_dates_and_tests():
    visit = date(2026, 12, 1)
    assert review_report_service.resolve_review_date("15 days", visit) == "2026-12-16"
    assert review_report_service.resolve_review_date("2 weeks", visit) == "2026-12-15"
    assert review_report_service.resolve_review_date("2027-01-10", visit) == "2027-01-10"

    tests = review_report_service.extract_advised_tests({
        "tests": ["ECG", "Lipid profile"],
        "investigations": ["ECG", "MRI"],
    })
    assert tests == ["ECG", "Lipid profile", "MRI"]
