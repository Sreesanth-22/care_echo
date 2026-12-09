"""Drug resolution rules: brand vs generic intent, strength safety, locked fields.

`formulary_drugs.drug_name` is a BRAND; `chemical_name` is the GENERIC.
"""
from services import correction_service as cs

FORMULARY = [
    {"drug_name": "DOLO 650", "chemical_name": "Paracetamol"},
    {"drug_name": "CROCIN 650", "chemical_name": "Paracetamol"},
    {"drug_name": "CALPOL 500", "chemical_name": "Paracetamol"},
    {"drug_name": "CAL", "chemical_name": "Calcium"},
    {"drug_name": "ECOSPRIN 75", "chemical_name": "Aspirin"},
    {"drug_name": "ECOSPRIN 150", "chemical_name": "Aspirin"},
    {"drug_name": "ATORVA 10", "chemical_name": "Atorvastatin"},
    {"drug_name": "ATORVA 40", "chemical_name": "Atorvastatin"},
    {"drug_name": "STORVAS 10", "chemical_name": "Atorvastatin"},
    {"drug_name": "METFORMIN SR 500", "chemical_name": "Metformin"},
    {"drug_name": "GLYCOMET 500", "chemical_name": "Metformin"},
]


def _one(spoken, **kw):
    fv, amb = cs.correct_medications(None, {"medications": [{"drug": spoken}]}, formulary=FORMULARY, **kw)
    return fv["medications"][0], amb.get("0")


def test_spoken_generic_stays_generic_and_is_never_rewritten_to_a_brand():
    row, amb = _one("Paracetamol 650mg")
    assert amb is None
    assert row["drug"] == "Paracetamol 650mg"
    assert row["intent"] == "generic"
    assert row["chemical_name"] == "Paracetamol"
    assert "DOLO 650" in row["brand_candidates"]          # offered, not applied
    assert "DOLO" not in row["drug"].upper()


def test_generic_typo_still_resolves_to_generic():
    row, amb = _one("Paracetamole 650mg")
    assert amb is None and row["intent"] == "generic" and row["drug"] == "Paracetamol 650mg"


def test_metformin_does_not_silently_become_the_sr_formulation():
    row, amb = _one("Metformin 500mg")
    assert row["intent"] == "generic"
    assert "SR" not in row["drug"].upper()


def test_spoken_brand_is_corrected_to_the_formulary_brand():
    row, amb = _one("Dolo 650")
    assert amb is None
    assert row["drug"] == "DOLO 650" and row["intent"] == "brand"
    assert row["chemical_name"] == "Paracetamol"


def test_brand_typo_with_strength_resolves_to_the_right_strength():
    row, amb = _one("Ecospirin 75")
    assert amb is None and row["drug"] == "ECOSPRIN 75"


def test_strength_is_not_duplicated_or_merged_into_the_name():
    row, _ = _one("Atorva 40mg")
    assert row["drug"] == "ATORVA 40"                      # not "ATORVA 40 40mg"
    row, _ = _one("Dolo 650")
    assert row["drug"].count("650") == 1


def test_conflicting_strength_is_flagged_not_merged():
    row, amb = _one("Atorva 20mg")
    assert row["formulary_matched"] is False
    assert row["drug"] == "Atorva 20mg"                    # clinician's words untouched
    assert amb["reason"] == "strength_mismatch"
    assert {"ATORVA 10", "ATORVA 40"} <= {c["drug_name"] for c in amb["candidates"]}


def test_family_name_without_strength_is_ambiguous_not_arbitrary():
    row, amb = _one("Ecosprin")
    assert row["formulary_matched"] is False
    names = {c["drug_name"] for c in amb["candidates"]}
    assert {"ECOSPRIN 75", "ECOSPRIN 150"} <= names


def test_partial_name_is_ambiguous_across_brands():
    row, amb = _one("Atorva")
    assert row["formulary_matched"] is False and amb is not None
    assert {"ATORVA 10", "ATORVA 40"} <= {c["drug_name"] for c in amb["candidates"]}


def test_short_formulary_name_cannot_capture_a_longer_spoken_name():
    row, amb = _one("Calpol")
    assert row["drug"] != "CAL"
    assert row.get("formulary_matched") is not True or row["drug"].startswith("CALPOL")


def test_unknown_drug_is_flagged_without_misleading_candidates():
    row, amb = _one("Pantocid 40")
    assert row["formulary_matched"] is False
    assert all(c["drug_name"] != "ATORVA 40" for c in amb["candidates"])


def test_spoken_form_is_kept():
    row, _ = _one("Ecospirin 75")
    assert row["spoken_as"] == "Ecospirin 75"


def test_locked_field_is_flagged_but_never_rewritten():
    meds = {"medications": [{"drug": "Paracetamol 650mg"}, {"drug": "Atorva 20mg"}]}
    fv, amb = cs.correct_draft_fields(None, meds, locked={"medications"}, formulary=FORMULARY)
    assert fv["medications"][0] == {"drug": "Paracetamol 650mg"}
    assert fv["medications"][1] == {"drug": "Atorva 20mg"}
    assert "1" in amb["medications"]                       # still flagged


def test_clinician_verified_rows_are_left_alone():
    row = {"drug": "Anything", "formulary_verified": True, "intent": "generic"}
    fv, amb = cs.correct_medications(None, {"medications": [row]}, formulary=FORMULARY)
    assert fv["medications"][0] == row and amb == {}


def test_resolution_is_idempotent_across_draft_cycles():
    fv1, _ = cs.correct_medications(None, {"medications": [{"drug": "Paracetamol 650mg"}]}, formulary=FORMULARY)
    fv2, _ = cs.correct_medications(None, fv1, formulary=FORMULARY)
    assert fv1 == fv2


def test_autocomplete_offers_the_generic_first():
    results = cs.search_formulary(None, "paracetamol", limit=5, formulary=FORMULARY)
    assert results[0]["kind"] == "generic" and results[0]["drug_name"] == "Paracetamol"
    assert any(r["kind"] == "brand" and r["drug_name"] == "DOLO 650" for r in results)
