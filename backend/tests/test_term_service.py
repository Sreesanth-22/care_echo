"""Neurology correction layer: what the matcher marks sure, unclear, or leaves alone."""
import json

from services import term_service as ts

TEMPLATE = {"sections": [{"fields": [{"key": "present_complaints"}, {"key": "findings"},
                                     {"key": "provisional_diagnosis"}, {"key": "tests"}]}]}


def _summary(text):
    return [(c["status"], c["span"], c.get("term")) for c in ts.find_terms(text)]


def test_exact_terms_aliases_and_tamil_are_sure_matches():
    assert _summary("Headache, photophobia; thalai vali; valippu; GTCS") == [
        ("matched", "Headache", "Headache"), ("matched", "photophobia", "Photophobia"),
        ("matched", "thalai vali", "Headache"), ("matched", "valippu", "Seizure"),
        ("matched", "GTCS", "Generalised tonic-clonic seizure"),
    ]


def test_longest_phrase_wins_and_span_is_the_doctors_words():
    chips = ts.find_terms("Likely acute ischemic stroke, left MCA territory.")
    assert [c["span"] for c in chips] == ["acute ischemic stroke", "left MCA territory"]
    assert ts.find_terms("Bell's palsy")[0]["span"] == "Bell's palsy"


def test_misspellings_are_unclear_with_closest_terms():
    chip = ts.find_terms("parkinsons disase")[0]
    assert chip["status"] == "ambiguous"
    assert chip["candidates"][0]["term"] == "Parkinson's disease"
    assert "term" not in chip


def test_everyday_words_raise_nothing():
    assert ts.find_terms("The patient reports feeling tired, eating well, came with daughter.") == []
    assert ts.find_terms("for 2 days since morning, cannot close my door") == []


def test_negated_terms_are_marked():
    chips = {c["span"]: c["negated"] for c in ts.find_terms("Headache. No weakness or vision loss.")}
    assert chips == {"Headache": False, "weakness": True, "vision loss": True}


def test_picks_apply_per_field_and_list_items_are_matched():
    values = {"provisional_diagnosis": "Migrane", "tests": ["MRI brain", "EEG"], "findings": "Migrane"}
    picks = {"provisional_diagnosis": {"migrane": {"term_id": "neuro.diagnosis.migraine", "keep": False}}}
    chips = ts.chips_for_values(values, TEMPLATE, picks)
    assert chips["provisional_diagnosis"][0]["status"] == "confirmed"
    assert chips["findings"][0]["status"] == "ambiguous"          # a pick is for its own field only
    assert [(c["item"], c["term"]) for c in chips["tests"]] == [(0, "MRI brain"), (1, "EEG")]
    assert len(ts.unresolved(chips)) == 1


def test_term_lists_are_well_formed():
    for department in ("neurology", "nephrology", "orthopedics", "cardiology", "diabetology", "ent", "general_medicine"):
        data = json.loads((ts.TERMS_DIR / f"{department}.json").read_text(encoding="utf-8"))
        ids = [t["id"] for t in data["terms"]]
        assert len(ids) == len(set(ids)), department
        assert all(t["category"] in ("symptom", "sign", "diagnosis", "test") for t in data["terms"]), department


NEPHRO = {"department": "Nephrology",
          "sections": [{"fields": [{"key": "complaints"}, {"key": "diagnosis"}, {"key": "present_complaints"}]}]}


def test_each_department_matches_against_its_own_list():
    chips = ts.chips_for_values({"complaints": "Leg swelling, frothy urine", "diagnosis": "CKD, diabetic nefropathy"}, NEPHRO)
    assert [(c["status"], c.get("term")) for c in chips["complaints"]] == [("matched", "Edema"), ("matched", "Frothy urine")]
    unclear = chips["diagnosis"][1]
    assert unclear["status"] == "ambiguous" and unclear["candidates"][0]["term"] == "Diabetic nephropathy"
    # A neurology term in a nephrology note is not looked up in the neurology list.
    assert ts.chips_for_values({"present_complaints": "photophobia"}, NEPHRO) == {}
    assert ts.chips_for_values({"present_complaints": "photophobia"}, TEMPLATE)["present_complaints"][0]["term"] == "Photophobia"


def test_a_department_without_a_list_gets_no_chips():
    assert ts.chips_for_values({"complaints": "Leg swelling"}, {**NEPHRO, "department": "Dermatology"}) == {}


ORTHO = {"department": "Orthopedics",
         "sections": [{"fields": [{"key": "present_complaints"}, {"key": "provisional_diagnosis"}, {"key": "tests"}]}]}


def test_orthopedics_terms_and_tamil_aliases():
    chips = ts.chips_for_values({
        "present_complaints": "Right knee pain, muzhangaal vali, iduppu vali",
        "provisional_diagnosis": "OA knee, PIVD, Ostearthritis",
        "tests": ["X-Ray LS spine", "DEXA"],
    }, ORTHO)
    assert [c.get("term") for c in chips["present_complaints"]] == ["Knee pain", "Knee pain", "Low back pain"]
    dx = chips["provisional_diagnosis"]
    assert [(c["status"], c.get("term")) for c in dx[:2]] == [("matched", "Osteoarthritis knee"), ("matched", "Lumbar disc prolapse")]
    assert dx[2]["status"] == "ambiguous" and dx[2]["candidates"][0]["term"] == "Osteoarthritis"
    assert [c["term"] for c in chips["tests"]] == ["X-Ray LS spine", "Bone mineral density"]
    # Ortho notes are not checked against the neurology list.
    assert ts.chips_for_values({"present_complaints": "photophobia"}, ORTHO) == {}
