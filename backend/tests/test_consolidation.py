"""How a value from one recording meets the value another recording left."""
from services import consolidation_service as cs

T1 = {"role": "nurse", "take": 1, "recording_id": "r1"}
T2 = {"role": "nurse", "take": 2, "recording_id": "r2"}
JR = {"role": "junior_doctor", "take": 1, "recording_id": "j1"}
SR = {"role": "senior_doctor", "take": 1, "recording_id": "s1"}
TEXT = {"type": "text"}


def _merge(key, field, new, cur, origin, conflicts, role="nurse", doc_keys=()):
    return cs.merge_value(key=key, field=field, new_value=new, cur_value=cur, new_origin=origin,
                          conflicts=conflicts, role=role, doc_keys=set(doc_keys))


def test_empty_field_takes_the_value_and_remembers_its_take():
    c = {}
    assert _merge("bp", TEXT, "130/80", None, T1, c) == (True, "130/80")
    assert c["_origins"]["bp"]["recording_id"] == "r1"


def test_same_take_correcting_itself_replaces():
    c = {"_origins": {"bp": T1}}
    assert _merge("bp", TEXT, "140/90", "130/80", T1, c) == (True, "140/90")
    assert not cs.open_conflicts(c)


def test_same_value_from_another_take_is_kept_without_conflict():
    c = {"_origins": {"bp": T1}}
    assert _merge("bp", TEXT, "130/80 mmHg", "130/80", T2, c) == (False, "130/80")
    assert not cs.open_conflicts(c)


def test_retake_with_a_different_value_is_a_conflict():
    c = {"_origins": {"bp": T1}}
    assert _merge("bp", TEXT, "140/90", "130/80", T2, c) == (False, "130/80")
    conflict = cs.open_conflicts(c)["bp"]
    assert [x["value"] for x in conflict["candidates"]] == ["130/80", "140/90"]
    # a third take adds a third value; the same take again only updates its own
    _merge("bp", TEXT, "150/95", "130/80", {**T2, "recording_id": "r3", "take": 3}, c)
    _merge("bp", TEXT, "141/90", "130/80", T2, c)
    assert [x["value"] for x in c["bp"]["candidates"]] == ["130/80", "141/90", "150/95"]


def test_nurse_and_doctor_vitals_disagree_is_a_conflict():
    c = {"_origins": {"bp": T1}}
    _merge("bp", TEXT, "120/80", "130/80", JR, c, role="junior_doctor")
    assert "bp" in cs.open_conflicts(c)


def test_senior_over_junior_on_doctor_fields_wins():
    c = {"_origins": {"diagnosis": JR}}
    assert _merge("diagnosis", TEXT, "Migraine", "Tension headache", SR, c,
                  role="senior_doctor", doc_keys={"diagnosis"}) == (True, "Migraine")
    assert not cs.open_conflicts(c)


def test_free_text_is_merged_by_the_model_not_a_conflict():
    c = {"_origins": {"history": T1}}
    assert _merge("history", {"type": "textarea"}, "a and b", "a", T2, c)[0] is True


def test_lists_are_unions():
    c = {"_origins": {"inv": T1}}
    applied, value = _merge("inv", {"type": "checkbox_group"}, ["MRI", "EEG"], ["EEG", "CBC"], T2, c)
    assert applied and value == ["EEG", "CBC", "MRI"]


def test_yes_no_answers_compare_by_answer():
    c = {"_origins": {"dm": T1}}
    f = {"type": "boolean_with_text"}
    assert _merge("dm", f, {"answer": True, "details": "5 yrs"}, {"answer": True, "details": ""}, T2, c)[0] is False
    _merge("dm", f, {"answer": False, "details": ""}, {"answer": True, "details": ""}, T2, c)
    assert "dm" in cs.open_conflicts(c)


MEDS = {"type": "list", "item_fields": [{"key": "drug"}]}


def test_medications_match_by_drug():
    c = {"_origins": {"medications": JR}}
    cur = [{"drug": "Levetiracetam 500", "morning": "1", "night": "1"}]
    new = [{"drug": "levetiracetam 500", "morning": "1", "night": "0"},     # dose changed
           {"drug": "Pantoprazole 40", "morning": "1"}]                     # new drug
    applied, rows = _merge("medications", MEDS, new, cur, {**JR, "recording_id": "j2", "take": 2},
                           c, role="junior_doctor")
    assert applied and [r["drug"] for r in rows] == ["Levetiracetam 500", "Pantoprazole 40"]
    assert rows[0]["night"] == "1"                                          # kept until picked
    assert "medications::levetiracetam 500" in cs.open_conflicts(c)
    # a drug left out by a later take is not removed
    _, rows2 = _merge("medications", MEDS, [], rows, {**JR, "recording_id": "j3", "take": 3},
                      c, role="junior_doctor")
    assert len(rows2) == 2


def test_pick_and_typed_and_edit_resolve():
    c = {"_origins": {"bp": T1}}
    _merge("bp", TEXT, "140/90", "130/80", T2, c)
    values, field = cs.resolve({"bp": "130/80"}, c, "bp", 1, None, "Dr. Sumathi")
    assert values["bp"] == "140/90" and field == "bp" and c["bp"]["status"] == "resolved"
    assert c["_origins"]["bp"]["recording_id"] == "r2"
    # resolved entries stay; a later disagreement re-opens with history kept
    _merge("bp", TEXT, "150/95", "140/90", {**T1, "recording_id": "r9", "take": 9}, c)
    assert c["bp"]["status"] == "open" and c["bp"]["history"][0]["by"] == "Dr. Sumathi"
    values, _ = cs.resolve(values, c, "bp", None, "145/90", "Dr. Sumathi")
    assert values["bp"] == "145/90" and c["bp"]["typed"] == "145/90"

    c2 = {"_origins": {"bp": T1}}
    _merge("bp", TEXT, "140/90", "130/80", T2, c2)
    assert cs.resolve_by_edit(c2, "bp", {"bp": "135/85"}, "Dr. X")
    assert c2["bp"]["status"] == "resolved" and c2["bp"]["typed"] == "135/85"
