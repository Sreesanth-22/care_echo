from rapidfuzz import fuzz
from services.vocab_service import _score, THRESHOLD, correct


def test_phonetic_agreement_lifts_a_score_that_edit_distance_alone_would_miss():
    candidate, canonical = "kaardase", "cardace"

    plain_ratio = fuzz.ratio(candidate, canonical)
    boosted = _score(candidate, canonical)

    assert plain_ratio < THRESHOLD
    assert boosted >= THRESHOLD

def test_object_rows_pass_through_untouched_when_no_sub_field_is_tagged(monkeypatch):
    monkeypatch.setattr(
        "services.drug_service.get_doctor_drugs",
        lambda db, doctor_name: [{"drug_name": "Ecosprin 75mg", "chemical_name": None}],
    )
    monkeypatch.setattr("services.drug_service.get_formulary_drugs", lambda db: [])

    field = {
        "key": "medications",
        "type": "list",
        "vocab_domain": "medication",
        "item_fields": [{"key": "drug"}, {"key": "frequency"}],   # neither tagged
    }
    template = {"sections": [{"section_id": "s", "fields": [field]}]}
    values = {"medications": [{"drug": "Ecospin 75mg", "frequency": "OD"}]}

    result, changes, flags = correct(values, template, "SENIOR_DOCTOR", db=None, doctor_name="ARUN KUMAR U")

    assert result == values
    assert changes == []