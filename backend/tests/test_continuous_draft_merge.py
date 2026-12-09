"""Merge behaviour of the live draft, with the LLM and the database faked."""
import asyncio
import copy
from types import SimpleNamespace
from unittest.mock import patch

from services import continuous_draft_service as cds

MED_FIELDS = [
    {"key": "drug"}, {"key": "morning", "type": "boolean"}, {"key": "afternoon", "type": "boolean"},
    {"key": "evening", "type": "boolean"}, {"key": "night", "type": "boolean"}, {"key": "duration"},
]
TEMPLATE = {"template_id": "t", "sections": [
    {"section_id": "allergy", "title": "Allergy", "fields": [
        {"key": "drug_allergy", "label": "Allergy", "type": "boolean_with_text", "roles": ["NURSE"],
         "instructions": "Name the allergen only. Do not guess NO from silence."}]},
    {"section_id": "history", "title": "History", "fields": [
        {"key": "dm", "label": "DM", "type": "boolean", "roles": ["JUNIOR_DOCTOR", "SENIOR_DOCTOR"],
         "instructions": "Diabetes Mellitus. Silence is never NO."},
        {"key": "notes", "label": "Notes", "type": "textarea", "default": "Not discussed",
         "roles": ["JUNIOR_DOCTOR", "SENIOR_DOCTOR"]}]},
    {"section_id": "medications", "title": "Medications", "fields": [
        {"key": "medications", "label": "Medications", "type": "list", "item_fields": MED_FIELDS,
         "roles": ["JUNIOR_DOCTOR", "SENIOR_DOCTOR"]}]},
]}
FORMULARY = [
    {"drug_name": "DOLO 650", "chemical_name": "Paracetamol"},
    {"drug_name": "ATORVA 10", "chemical_name": "Atorvastatin"},
    {"drug_name": "ATORVA 40", "chemical_name": "Atorvastatin"},
]
LINES = [{"segment_id": "junior_doctor_0", "original": "x", "translated": "He has diabetes."},
         {"segment_id": "junior_doctor_1", "original": "y", "translated": "Start paracetamol 650."}]
def _more(n):
    """The transcript a later cycle sees: the same lines plus n new ones. (A
    cycle with nothing new is skipped, so a 'next cycle' needs new speech.)"""
    return LINES + [{"segment_id": f"junior_doctor_{2 + i}", "original": "z", "translated": f"Okay {i}."}
                    for i in range(n)]


KEYS = ("field_values", "jr_field_values", "locked_fields", "source_map", "ambiguities", "session_ids", "approvals",
        "draft_progress")


class FakeDB:
    """`store` is what is committed; the note object is the in-memory copy."""
    def __init__(self, store):
        self.store, self.row_locked, self.note = store, False, None
    def refresh(self, note, with_for_update=False):
        self.row_locked = self.row_locked or with_for_update
        for k in KEYS:
            setattr(note, k, copy.deepcopy(self.store[k]))
    def commit(self):
        if self.note is not None:
            self.flush_note(self.note)
    def flush_note(self, note):
        for k in KEYS:
            self.store[k] = copy.deepcopy(getattr(note, k))


def _setup(**over):
    store = {"field_values": {}, "jr_field_values": {}, "locked_fields": [], "source_map": {},
             "ambiguities": {}, "session_ids": [], "approvals": {}, "draft_progress": {}}
    store.update(over)
    db = FakeDB(store)
    note = SimpleNamespace(id="n1", **{k: copy.deepcopy(v) for k, v in store.items()})
    db.note = note
    session = SimpleNamespace(id="s1", uhid="U1", template_id="t", created_at=None,
                              nurse_transcript=[], junior_transcript=[], transcript=[])
    return db, note, session


def _run(db, note, session, role, llm_json, lines=LINES, during_llm=None, prompts=None):
    async def fake_generate(system, user, **kw):
        if prompts is not None:
            prompts.append(user)
        if during_llm:
            during_llm(db)
        return llm_json
    async def go():
        with patch.object(cds.template_service, "load_template", return_value=TEMPLATE), \
             patch.object(cds.note_service, "get_or_create_note_for_session", return_value=note), \
             patch.object(cds.llm_service, "generate", new=fake_generate), \
             patch.object(cds.drug_service, "get_formulary_drugs", return_value=FORMULARY):
            res = await cds.generate_continuous_draft(db, session, role, copy.deepcopy(lines))
        db.flush_note(note)
        return res
    return asyncio.run(go())


def _j(fields=None, sources=None, ambiguities=None):
    import json
    return json.dumps({"field_values": fields or {}, "source_map": sources or {}, "ambiguities": ambiguities or {}})


def test_edit_saved_while_the_model_was_thinking_survives():
    db, note, session = _setup(field_values={"notes": "old"})
    def doctor_edits_meanwhile(db):
        db.store["field_values"]["notes"] = "typed by doctor"
        db.store["locked_fields"] = ["notes"]
    res = _run(db, note, session, "junior_doctor", _j({"notes": "AI wrote this"}),
               during_llm=doctor_edits_meanwhile)
    assert db.row_locked
    assert res["field_values"]["notes"] == "typed by doctor"
    assert "notes" in res["locked_fields"]


def test_empty_model_values_do_not_wipe_existing_fields():
    meds = [{"drug": "Paracetamol 650mg", "morning": True}]
    db, note, session = _setup(field_values={"dm": True, "medications": meds, "notes": "kept"})
    res = _run(db, note, session, "junior_doctor",
               _j({"dm": "", "medications": [], "notes": "Not discussed"}))
    assert res["field_values"]["dm"] is True
    assert res["field_values"]["notes"] == "kept"
    assert res["field_values"]["medications"][0]["drug"] == "Paracetamol 650mg"


def test_values_are_stored_the_way_the_form_edits_them():
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor", _j({"dm": "Yes"}, {"dm": [{"segment_id": "junior_doctor_0", "quote": "diabetes"}]}))
    assert res["field_values"]["dm"] is True            # not the string "YES"

    db, note, session = _setup()
    res = _run(db, note, session, "nurse", _j({"drug_allergy": {"answer": "No", "text": "Sulfa"}},
               {"drug_allergy": [{"segment_id": "nurse_0", "quote": "sulfa"}]}),
               lines=[{"segment_id": "nurse_0", "original": "a", "translated": "allergic to sulfa"}])
    assert res["field_values"]["drug_allergy"] == {"answer": False, "details": "Sulfa"}


def test_allergy_placeholder_does_not_replace_a_real_answer():
    existing = {"answer": True, "details": "Penicillin"}
    db, note, session = _setup(field_values={"drug_allergy": existing})
    res = _run(db, note, session, "nurse", _j({"drug_allergy": {"answer": None, "text": "Not discussed"}}),
               lines=[{"segment_id": "nurse_0", "original": "a", "translated": "hello"}])
    assert res["field_values"]["drug_allergy"] == existing


def test_ambiguity_persists_until_the_clinician_edits_the_field():
    amb = {"dm": {"message": "Did the patient say diabetes or pre-diabetes?", "quote": "sugar problem"}}
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor", _j(ambiguities=amb))
    assert "dm" in res["ambiguities"]

    res = _run(db, note, session, "junior_doctor", _j(), lines=_more(1))   # next cycle says nothing
    assert "dm" in res["ambiguities"]                              # used to be wiped here

    db.store["locked_fields"] = ["dm"]                             # clinician edits the field
    res = _run(db, note, session, "junior_doctor", _j(), lines=_more(2))
    assert "dm" not in res["ambiguities"]


def test_generic_is_kept_and_unclear_rows_are_flagged_with_the_new_shape():
    meds = [{"drug": "Paracetamol 650mg", "morning": True}, {"drug": "Atorva 20mg", "night": True}]
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor",
               _j({"medications": meds}, {"medications": [{"segment_id": "junior_doctor_1", "quote": "paracetamol"}]}))
    rows = res["field_values"]["medications"]
    assert rows[0]["drug"] == "Paracetamol 650mg" and rows[0]["intent"] == "generic"
    assert rows[1]["formulary_matched"] is False
    med_amb = res["ambiguities"]["medications"]
    assert "1" in med_amb["rows"] and "0" not in med_amb["rows"]
    assert med_amb["message"]                                      # the UI used to show "undefined"


def test_a_value_with_no_cited_evidence_is_flagged_not_trusted():
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor", _j({"notes": "Has diabetes"}))
    assert res["field_values"]["notes"] == "Has diabetes"
    assert res["ambiguities"]["notes"]["message"] == cds._UNGROUNDED_MSG

    res = _run(db, note, session, "junior_doctor", _j({"notes": "Has diabetes"},
               {"notes": [{"segment_id": "junior_doctor_0", "quote": "diabetes"}]}), lines=_more(1))
    assert "notes" not in res["ambiguities"]                       # evidence arrived: flag cleared


QA_LINES = [{"segment_id": "junior_doctor_0", "original": "a", "translated": "Do you have sugar?"},
            {"segment_id": "junior_doctor_1", "original": "b", "translated": "I could not sleep last night."},
            {"segment_id": "junior_doctor_2", "original": "c", "translated": "No sugar, no BP."}]


def test_yes_no_from_silence_is_not_written():
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor", _j({"dm": "NO"}), lines=QA_LINES[:2])
    assert res["field_values"].get("dm") is None
    assert "dm" not in res["ambiguities"]          # nothing was said, so nothing to ask


def test_yes_no_resting_on_an_unanswered_question_is_raised_not_written():
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor",
               _j({"dm": "NO"}, {"dm": [{"segment_id": "junior_doctor_0", "quote": "Do you have sugar?"}]}),
               lines=QA_LINES[:2])
    assert res["field_values"].get("dm") is None
    assert res["ambiguities"]["dm"]["message"] == cds._ASKED_NOT_ANSWERED_MSG


def test_yes_no_with_a_spoken_answer_is_written_and_clears_the_question():
    db, note, session = _setup()
    _run(db, note, session, "junior_doctor",
         _j({"dm": "NO"}, {"dm": [{"segment_id": "junior_doctor_0", "quote": "sugar?"}]}), lines=QA_LINES[:2])
    res = _run(db, note, session, "junior_doctor",
               _j({"dm": "NO"}, {"dm": [{"segment_id": "junior_doctor_0", "quote": "sugar?"},
                                        {"segment_id": "junior_doctor_2", "quote": "No sugar"}]}),
               lines=QA_LINES)
    assert res["field_values"]["dm"] is False
    assert "dm" not in res["ambiguities"]


def test_unsupported_yes_no_keeps_the_allergen_text():
    db, note, session = _setup()
    res = _run(db, note, session, "nurse", _j({"drug_allergy": {"answer": "YES", "text": "sulpha"}}),
               lines=[{"segment_id": "nurse_0", "original": "x", "translated": "BP is fine."}])
    assert res["field_values"]["drug_allergy"] == {"answer": None, "details": "sulpha"}


def test_template_instructions_reach_the_model():
    prompts = []
    db, note, session = _setup()
    _run(db, note, session, "junior_doctor", _j(), prompts=prompts)
    assert "Silence is never NO" in prompts[0]


def test_transcript_window_cuts_between_segments_not_inside_one():
    lines = [{"segment_id": f"s{i}", "translated": f"sentence number {i} " * 5} for i in range(40)]
    text = cds._format_indexed_english(lines, max_chars=400)
    rows = text.split("\n")
    assert all(r.startswith("[seg:") for r in rows)
    assert rows[-1].startswith("[seg:s39]") and len(text) <= 400


def test_senior_only_visit_does_not_invent_a_junior_baseline():
    db, note, session = _setup()
    session.transcript = [{"segment_id": "senior_doctor_0", "original": "a", "translated": "He has diabetes."}]
    res = _run(db, note, session, "senior_doctor", _j({"dm": "Yes"}),
               lines=session.transcript)
    assert res["jr_field_values"] == {}
    res = _run(db, note, session, "senior_doctor", _j({"notes": "stable"}), lines=session.transcript)
    assert res["diffs"] == {}                                      # no false "Modified by Sr."


def test_yes_no_strings_and_booleans_do_not_create_false_diffs():
    d = cds.compute_jr_sr_diffs(TEMPLATE, {"dm": "YES"}, {"dm": True})
    assert d == {}


def test_a_failed_cycle_does_not_skip_lines():
    """Lines sent in a cycle whose reply was cut off are sent again next time,
    and the draft the clinician sees is kept, not replaced by an error."""
    prompts = []
    db, note, session = _setup()
    res = _run(db, note, session, "junior_doctor", '{"field_values": {"dm": "Ye', prompts=prompts)
    assert res["draft_status"] == "incomplete"
    assert db.store["draft_progress"] == {}                         # nothing marked as read
    assert "He has diabetes." in prompts[0]

    prompts.clear()
    res = _run(db, note, session, "junior_doctor", _j({"dm": "Yes"},
               {"dm": [{"segment_id": "junior_doctor_0", "quote": "diabetes"}]}), lines=_more(1), prompts=prompts)
    assert res["draft_status"] == "ok" and res["field_values"]["dm"] is True
    assert "He has diabetes." in prompts[0]                        # the missed line came back
    assert db.store["draft_progress"]["junior_doctor"]["upto"] == 3


def test_unread_lines_are_sent_oldest_first_when_they_do_not_fit():
    lines = [{"segment_id": f"s{i}", "translated": f"sentence number {i} " * 5} for i in range(40)]
    text, upto, behind = cds._select_window(lines, 0, 400)
    assert text.startswith("[seg:s0]") and behind and 0 < upto < 40
    text2, upto2, _ = cds._select_window(lines, upto, 400)
    assert f"[seg:s{upto}]" in text2 and upto2 > upto


def test_a_new_recording_starts_reading_from_the_top():
    lines = [{"segment_id": "a", "original": "new first line"}]
    assert cds._resume_point(lines, {"upto": 1, "last": "old line"}) == 0
    assert cds._resume_point(lines, {"upto": 1, "last": "new first line"}) == 1
    assert cds._resume_point(lines, {"upto": 5, "last": "x"}) == 0
