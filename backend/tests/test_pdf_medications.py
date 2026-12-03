from types import SimpleNamespace
from services.pdf_service import build_note_pdf
from services.template_service import load_template


def test_pdf_generation_with_medication_timing_checkboxes():
    template = load_template("cardiology_initial_assessment")
    values = {
        "chief_complaint": "Chest discomfort for 2 days",
        "medications": [
            {
                "drug": "Aspirin 75mg",
                "morning": True,
                "afternoon": False,
                "evening": False,
                "night": True,
                "duration": "5 days",
            },
            {
                "drug": "Atorvastatin 20mg",
                "morning": False,
                "afternoon": False,
                "evening": False,
                "night": True,
                "duration": "1 month",
            },
            {
                "drug": "Paracetamol 650mg",
                "morning": False,
                "afternoon": False,
                "evening": False,
                "night": False,
                "duration": "",
            },
        ],
    }

    mock_note = SimpleNamespace(
        uhid="KGH019",
        field_values=values,
        signature=None,
        doctor_name="Dr. Sumathi S",
        doctor_role="SENIOR_DOCTOR",
        created_at=None,
        signed_at=None,
        assigned_to=None,
        visit_date=None,
        approvals={},
    )

    pdf_bytes = build_note_pdf(template, mock_note, patient_name="Test Patient", patient_age=45, patient_sex="Male")
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 1000
    assert pdf_bytes.startswith(b"%PDF")


def test_pdf_generation_neurology_and_soap_medications():
    for tmpl_id in ("neurology_reassessment_opd", "soap_default"):
        template = load_template(tmpl_id)
        mock_note = SimpleNamespace(
            uhid="KGH020",
            field_values={
                "medications": [
                    {
                        "drug": "Levetiracetam 500mg",
                        "morning": True,
                        "afternoon": False,
                        "evening": False,
                        "night": True,
                        "duration": "1 month",
                    }
                ]
            },
            signature=None,
            doctor_name="Dr. Arun",
            doctor_role="SENIOR_DOCTOR",
            created_at=None,
            signed_at=None,
            assigned_to=None,
            visit_date=None,
            approvals={},
        )
        pdf_bytes = build_note_pdf(template, mock_note)
        assert isinstance(pdf_bytes, bytes)
        assert pdf_bytes.startswith(b"%PDF")


