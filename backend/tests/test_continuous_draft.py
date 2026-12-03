from unittest.mock import AsyncMock, MagicMock, patch
import uuid
from datetime import date

import pytest

from services import correction_service, continuous_draft_service


def test_correction_high_confidence_and_uncertain_candidates():
    mock_db = MagicMock()
    formulary = [
        {"drug_name": "ECOSPRIN 75MG TAB", "chemical_name": "ASPIRIN 75MG"},
        {"drug_name": "ATORVA 20MG TAB", "chemical_name": "ATORVASTATIN 20MG"},
        {"drug_name": "ATORVA 40MG TAB", "chemical_name": "ATORVASTATIN 40MG"},
        {"drug_name": "CLOPIDOGREL 75MG", "chemical_name": "CLOPIDOGREL"},
    ]
    with patch("services.drug_service.get_formulary_drugs", return_value=formulary):
        updated, ambiguities = correction_service.correct_draft_fields(
            mock_db,
            {
                "medications": [
                    {"drug": "Ecosprin 75mg tab", "morning": True, "duration": "30 days"},
                    {"drug": "Atorvstat 20mg", "night": True, "duration": "30 days"},
                ]
            },
        )

    assert updated["medications"][0]["drug"] == "ECOSPRIN 75MG TAB"
    assert updated["medications"][0]["formulary_matched"] is True
    assert updated["medications"][0]["chemical_name"] == "ASPIRIN 75MG"

    assert updated["medications"][1]["formulary_matched"] is False
    assert "medications" in ambiguities
    assert "1" in ambiguities["medications"]
    candidates = [c["drug_name"] for c in ambiguities["medications"]["1"]["candidates"]]
    assert any("ATORVA" in c for c in candidates)


def test_compute_jr_sr_diffs():
    template = {
        "sections": [
            {"section_id": "vitals", "fields": [{"key": "bp", "type": "text"}]},
            {"section_id": "clinical_notes", "fields": [{"key": "present_complaints", "type": "textarea"}]},
        ]
    }
    diffs = continuous_draft_service.compute_jr_sr_diffs(
        template,
        {"present_complaints": "Chest pain 2 days"},
        {"bp": "130/80", "present_complaints": "Chest pain 3 days, radiating to left arm"},
    )
    assert "present_complaints" in diffs
    assert "bp" not in diffs
    assert diffs["present_complaints"]["jr"] == "Chest pain 2 days"


@pytest.mark.anyio
async def test_continuous_draft_respects_locked_fields_and_builds_provenance():
    mock_db = MagicMock()
    session = MagicMock()
    session.id = uuid.uuid4()
    session.uhid = "UHID-100"
    session.template_id = "cardiology_initial_assessment"
    session.created_at = None
    session.nurse_transcript = [
        {"segment_id": "nurse_0", "original": "BP 130/80", "translated": "Blood pressure is 130/80"}
    ]

    note = MagicMock()
    note.id = uuid.uuid4()
    note.field_values = {"bp": "125/80"}
    note.jr_field_values = {}
    note.locked_fields = ["bp"]
    note.source_map = {}
    note.ambiguities = {}
    note.session_ids = [str(session.id)]

    llm_json = (
        '{"field_values": {"bp": "130/80", "pulse": "78"}, '
        '"source_map": {"pulse": [{"segment_id": "nurse_0", "quote": "pulse 78"}], '
        '"bp": [{"segment_id": "nurse_0", "quote": "130/80"}]}, '
        '"ambiguities": {"spo2": {"message": "SpO2 unclear", "quote": "oxygen ninety..."}}}'
    )

    with patch("services.note_service.get_visit_note", return_value=note), \
         patch("services.llm_service.generate", new=AsyncMock(return_value=llm_json)), \
         patch("services.drug_service.get_formulary_drugs", return_value=[]):
        res = await continuous_draft_service.generate_continuous_draft(
            mock_db, session, role="nurse", transcript_lines=session.nurse_transcript
        )

    # Locked 'bp' must NOT be overwritten
    assert res["field_values"]["bp"] == "125/80"
    # Unlocked 'pulse' is updated with provenance
    assert res["field_values"]["pulse"] == "78"
    assert res["source_map"]["pulse"][0]["role"] == "nurse"
    assert res["source_map"]["pulse"][0]["segment_id"] == "nurse_0"
    assert "spo2" in res["ambiguities"]
