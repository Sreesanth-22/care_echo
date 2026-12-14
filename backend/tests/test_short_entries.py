"""Drafted free-text fields are short entries, one per line (doctor feedback:
problem lists, not paragraphs). Templates say which style each field uses, the
prompt carries it, and the PDF prints several entries as bullets."""
from types import SimpleNamespace

import pytest

from services import continuous_draft_service as cds
from services import pdf_service, template_service

TEMPLATES = [
    "cardiology_initial_assessment", "diabetology_initial_assessment",
    "nephrology_initial_assessment", "neurology_initial_assessment",
    "orthopedics_initial_assessment", "reassessment_opd", "soap_default",
]


@pytest.mark.parametrize("template_id", TEMPLATES)
def test_every_free_text_field_names_its_style(template_id):
    template = template_service.load_template(template_id)
    for f in template_service.iter_fields(template):
        if f["type"] == "textarea":
            assert f.get("style") in ("points", "statements"), f["key"]
            assert "own words" not in (f.get("instructions") or ""), f["key"]


def test_diagnosis_and_advice_read_as_statements():
    template = template_service.load_template("cardiology_initial_assessment")
    style = {f["key"]: f.get("style") for f in template_service.iter_fields(template)}
    assert style["present_complaints"] == "points"
    assert style["findings"] == "points"
    assert style["provisional_diagnosis"] == "statements"
    assert style["other_instructions"] == "statements"


def test_prompt_states_the_one_line_per_entry_rule():
    system = cds._CONTINUOUS_DRAFT_SYSTEM
    assert 'style "points"' in system and 'style "statements"' in system
    assert "never a paragraph" in system


def test_pdf_bullets_several_entries_and_leaves_one_line_plain():
    field = {"key": "present_complaints", "type": "textarea"}
    assert pdf_service._format(field, "Chest pain, on exertion, 2 wks\n- Breathlessness, 1 wk\n\n") == [
        "•  Chest pain, on exertion, 2 wks",
        "•  Breathlessness, 1 wk",
    ]
    assert pdf_service._format(field, "Suspected unstable angina.") == ["Suspected unstable angina."]


def test_wrapped_bullet_continues_under_its_text():
    lines = pdf_service._lines("•  " + "word " * 60, pdf_service.FONT, pdf_service.BODY, 200)
    assert lines[0].startswith("•  ") and len(lines) > 1
    assert all(line.startswith("    ") for line in lines[1:])


@pytest.mark.parametrize("template_id", ["cardiology_initial_assessment", "diabetology_reassessment_opd"])
def test_pdf_builds_with_problem_lists(template_id):
    template = template_service.load_template(template_id)
    values = {
        "present_complaints": "Chest pain, retrosternal, on exertion, 2 wks\nBreathlessness, on climbing stairs, 1 wk",
        "findings": "BP 150/90, pulse 92\nNo: fever, vomiting, pedal oedema",
        "provisional_diagnosis": "Suspected unstable angina.",
        "new_complaints_diagnosis": "Foot burning, both feet, 1 month\nT2DM, not well controlled",
        "signs_and_symptoms": "No: foot ulcer, swelling",
        "other_instructions": "Keep salt below 5 g a day.\nWalk for 30 minutes every day.",
    }
    note = SimpleNamespace(uhid="KGH100", field_values=values, signature=None, doctor_name="Dr. Test",
                           doctor_role="SENIOR_DOCTOR", created_at=None, signed_at=None, assigned_to=None,
                           visit_date=None, approvals={})
    pdf = pdf_service.build_note_pdf(template, note, patient_name="Test Patient", patient_age=55, patient_sex="Male")
    assert pdf.startswith(b"%PDF")
