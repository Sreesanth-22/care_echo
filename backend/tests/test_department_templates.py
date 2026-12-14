"""Every department's forms: its own initial assessment, one shared reassessment."""
from types import SimpleNamespace

import pytest

from services import template_service
from services.pdf_service import build_note_pdf
from services.template_service import load_template

DEPARTMENTS = {
    "neurology": "Neurology",
    "nephrology": "Nephrology",
    "orthopedics": "Orthopedics",
    "cardiology": "Cardiology",
    "diabetology": "Diabetology",
    "general_medicine": "General Medicine",
}


def _keys(template):
    return [f["key"] for s in template["sections"] for f in s["fields"]]


@pytest.mark.parametrize("dept,name", DEPARTMENTS.items())
def test_initial_template_loads(dept, name):
    t = load_template(f"{dept}_initial_assessment")
    assert t["template_id"] == f"{dept}_initial_assessment"
    assert t["department"] == name
    keys = _keys(t)
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize("dept,name", DEPARTMENTS.items())
def test_reassessment_is_the_shared_form_named_for_the_department(dept, name):
    shared = load_template("reassessment_opd")
    t = load_template(f"{dept}_reassessment_opd")
    assert t["template_id"] == f"{dept}_reassessment_opd"
    assert t["department"] == name
    assert t["display_name"].endswith(name)
    assert t["sections"] == shared["sections"]
    initial = load_template(f"{dept}_initial_assessment")
    if initial.get("consultant"):
        assert t["consultant"] == initial["consultant"]
    # The shared file itself is not changed by a department's copy.
    assert "department" not in shared and shared["template_id"] == "reassessment_opd"


def test_ent_uses_its_own_form_for_reassessment():
    initial = load_template("ent_initial_assessment")
    t = load_template("ent_reassessment_opd")
    assert initial["department"] == t["department"] == "ENT"
    assert t["template_id"] == "ent_reassessment_opd"
    assert t["display_name"] == "Reassessment Record - ENT"
    assert t["sections"] == initial["sections"]
    assert t["consultant"] == initial["consultant"] == "Dr. Elango"
    assert "reassessment_form" not in t
    assert initial["template_id"] == "ent_initial_assessment"   # the initial form is not changed


def test_ent_and_general_medicine_pdfs_print():
    for tid, values in (
        ("ent_initial_assessment", {"temp": "98.4", "bp": "120/80", "pulse": "78", "spo2": "98", "weight": "60",
                                    "present_complaints": "Right ear discharge for 2 weeks", "findings": "Right TM central perforation",
                                    "provisional_diagnosis": "Right CSOM", "tests": ["Pure tone audiometry"],
                                    "medications": [{"drug": "Ciprofloxacin ear drops", "morning": True, "night": True}],
                                    "plan": "Keep ear dry; tympanoplasty later", "review_date": "2 weeks"}),
        ("ent_reassessment_opd", {"present_complaints": "Discharge stopped", "review_date": "1 month"}),
        ("general_medicine_initial_assessment", {"temp": "101", "pulse": "96", "bp": "110/70",
                                                 "present_complaints": "Fever for 3 days", "findings": "No pallor, chest clear",
                                                 "provisional_diagnosis": "Suspected viral fever", "tests": ["CBC", "Dengue NS1"],
                                                 "medications": [{"drug": "Tab. Paracetamol 650mg", "morning": True, "night": True}]}),
        ("general_medicine_reassessment_opd", {"patient_improved": "YES", "review_date": "1 week"}),
    ):
        assert _pdf(tid, values).startswith(b"%PDF"), tid


def test_only_one_reassessment_file():
    files = sorted(p.name for p in template_service.TEMPLATES_DIR.glob("*reassessment*.json"))
    assert files == ["reassessment_opd.json"]


def test_unknown_department_or_bad_id_is_not_found():
    assert load_template("dermatology_reassessment_opd") is None
    assert load_template("../templates/neurology_initial_assessment") is None
    assert template_service.is_reassessment("cardiology_reassessment_opd")
    assert not template_service.is_reassessment("cardiology_initial_assessment")


def _pdf(tid, values):
    note = SimpleNamespace(uhid="KGH-1", field_values=values, approvals={}, status="DRAFT",
                           created_at=None, updated_at=None, approved_at=None, visit_date=None)
    return build_note_pdf(load_template(tid), note, "Test Patient", 58, "M")


def test_cardiology_initial_pdf_prints():
    pdf = _pdf("cardiology_initial_assessment", {
        "pulse": "88", "bp": "150/90", "drug_allergy": {"answer": False, "details": ""},
        "dm": {"answer": True, "details": "2015"}, "ht": {"answer": True, "details": "10 years"},
        "dlp": {"answer": False, "details": ""}, "previous_mi": "NO", "previous_stent": "NO",
        "present_complaints": "Chest pain on exertion for 2 weeks", "findings": "S1 S2 normal, no murmur",
        "provisional_diagnosis": "Stable angina", "investigations": ["ECG", "ECHO"],
        "tests": ["Lipid profile", "TMT"], "medications": [{"drug": "Tab. Ecosprin 75mg", "morning": True}],
        "admission": "NO", "review_date": "1 month",
    })
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000


def test_diabetology_initial_pdf_prints():
    pdf = _pdf("diabetology_initial_assessment", {
        "temp": "98.4", "bp_lying": "140/90", "bp_sitting": "136/88", "bp_standing": "120/80",
        "height": "165", "weight": "82", "metabolic_diseases": "YES",
        "history_present_illness": "Type 2 DM for 8 years on Metformin", "present_complaints": "Burning feet",
        "provisional_diagnosis": "T2DM, uncontrolled; peripheral neuropathy", "plan": "Diet, walking 30 min",
        "family_history": "Mother diabetic", "smoking": "Past", "alcohol": "No",
        "tests": ["HbA1c", "Urine microalbumin"], "medications": [{"drug": "Tab. Metformin 500mg", "morning": True, "night": True}],
        "review_date": "3 months",
    })
    assert pdf.startswith(b"%PDF") and len(pdf) > 2000


def test_new_departments_nurse_fills_vitals_and_allergy_only():
    for tid in ("cardiology_initial_assessment", "diabetology_initial_assessment", "general_medicine_initial_assessment",
                "ent_initial_assessment", "reassessment_opd"):
        for s in load_template(tid)["sections"]:
            for f in s["fields"]:
                assert ("NURSE" in f.get("roles", [])) == (s["section_id"] in ("vitals", "allergy")), (tid, f["key"])


def test_new_departments_get_term_chips():
    from services import term_service as ts
    chips = ts.find_terms("Exertional chest pain, known CAD, post PTCA. Plan TMT and 2D echo.", "cardiology")
    assert {c.get("term") for c in chips} >= {"Coronary artery disease", "Post PTCA status", "Treadmill test", "2D echo"}
    chips = ts.find_terms("Known T2DM, burning feet, kaal erichal. Advised HbA1c and urine ACR.", "diabetology")
    assert {c.get("term") for c in chips} >= {"Type 2 diabetes mellitus", "Burning feet", "HbA1c", "Urine albumin creatinine ratio"}
    # Everyday words that look like short abbreviations raise nothing.
    assert ts.find_terms("BP 130/80 as noted by Dr. Raguram", "cardiology") == []


def test_ent_and_general_medicine_term_chips():
    from services import term_service as ts
    terms = {c.get("term") for c in ts.find_terms("Right ear discharge, kaadhu vali, CSOM with central perforation. Plan PTA.", "ent")}
    assert terms >= {"Ear discharge", "Ear pain", "Chronic suppurative otitis media", "Pure tone audiometry"}
    terms = {c.get("term") for c in ts.find_terms("Fever for 3 days, kaichal, viral fever. Advised CBC and dengue NS1.", "general_medicine")}
    assert terms >= {"Fever", "Viral fever", "Complete blood count", "Dengue NS1"}
    # Prescription and everyday words raise nothing.
    assert ts.find_terms("Cap. Amoxicillin 500, age 45", "general_medicine") == []
