"""Orthopedics forms: templates load, nurse fills vitals only, PDFs print every section."""
from types import SimpleNamespace

from services.pdf_service import build_note_pdf
from services.template_service import load_template

IDS = ("orthopedics_initial_assessment", "orthopedics_reassessment_opd")


def _fields(template):
    return [f for s in template["sections"] for f in s["fields"]]


def test_templates_load_with_department_and_consultant():
    for tid in IDS:
        t = load_template(tid)
        assert t["department"] == "Orthopedics" and t["consultant"] == "Dr. Ramesh"
        keys = [f["key"] for f in _fields(t)]
        assert len(keys) == len(set(keys)), tid


def test_nurse_fills_vitals_and_allergy_only():
    for tid in IDS:
        for s in load_template(tid)["sections"]:
            for f in s["fields"]:
                nurse = "NURSE" in f.get("roles", [])
                assert nurse == (s["section_id"] in ("vitals", "allergy")), (tid, f["key"])
                if s["section_id"] in ("vitals", "allergy"):
                    assert {"JUNIOR_DOCTOR", "SENIOR_DOCTOR"} <= set(f["roles"])


def _pdf(tid, values):
    note = SimpleNamespace(uhid="KGH-ORTHO-1", field_values=values, approvals={}, status="DRAFT",
                           created_at=None, updated_at=None, approved_at=None, visit_date=None)
    return build_note_pdf(load_template(tid), note, "Test Patient", 54, "F")


def test_initial_pdf_prints():
    pdf = _pdf(IDS[0], {
        "temp": "98.4", "pulse": "82", "bp": "130/80", "height": "158", "weight": "72",
        "drug_allergy": {"answer": "NO", "text": ""}, "metabolic_diseases": "YES", "pregnancy": "NO",
        "present_complaints": "Right knee pain for 6 months", "findings": "Crepitus +, McMurray negative",
        "provisional_diagnosis": "OA right knee", "side": "Right", "site": "knee", "pain_score": "7",
        "investigations": ["X-Ray", "BMD"], "tests": ["X-Ray right knee AP/lateral", "Vitamin D"],
        "referred_to": "Physiotherapy", "medications": [{"drug": "Tab. Aceclofenac 100mg", "morning": True, "night": True, "duration": "5 days"}],
        "admission": "NO", "review_date": "2 weeks",
    })
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000


def test_reassessment_pdf_prints():
    pdf = _pdf(IDS[1], {"pulse": "78", "bp": "128/82", "patient_improved": "YES",
                        "new_complaints_diagnosis": "None", "signs_and_symptoms": "Pain reduced, ROM improved",
                        "other_instructions": "Continue physiotherapy", "review_date": "1 month"})
    assert pdf.startswith(b"%PDF")
