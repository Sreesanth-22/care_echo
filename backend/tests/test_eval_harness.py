"""The accuracy test itself must score correctly: a right answer scores 100%,
and a Yes/No filled from silence is caught as invented."""
import json

from eval import run_eval
from eval.scoring import score_field
from services.llm import register_llm_provider
from services.llm.base import LLMCapabilities


class _Scripted:
    name = "scripted"
    capabilities = LLMCapabilities()

    def __init__(self, reply):
        self.reply = reply

    async def generate(self, system, user, **kw):
        return json.dumps(self.reply)


def _run(reply, tmp_path, cases="09"):
    register_llm_provider("scripted", lambda: _Scripted(reply))
    runs = run_eval.main(["--providers", "scripted", "--cases", cases, "--out", str(tmp_path), "--step", "10"])
    return runs[0]


def test_right_answer_scores_full_and_report_is_written(tmp_path):
    reply = {"field_values": {"present_complaints": "Headache for two days."},
             "source_map": {"present_complaints": [{"segment_id": "junior_doctor_0", "quote": "headache"}]},
             "ambiguities": {}}
    run = _run(reply, tmp_path)
    case = run["cases"][0]
    assert case["accuracy"] == 1.0
    assert case["hallucinated_fields"] == []
    assert list(tmp_path.glob("*_report.md"))


def test_no_from_silence_is_counted_as_invented(tmp_path):
    # The draft now drops an uncited Yes/No, so score a free-text guess instead.
    reply = {"field_values": {"present_complaints": "Headache for two days.", "provisional_diagnosis": "Migraine"},
             "source_map": {}, "ambiguities": {}}
    case = _run(reply, tmp_path)["cases"][0]
    assert case["hallucinated_fields"] == ["provisional_diagnosis"]


def test_guard_stops_no_from_silence_end_to_end(tmp_path):
    reply = {"field_values": {"present_complaints": "Headache for two days.", "dm": "NO", "ht": "NO"},
             "source_map": {"dm": [{"segment_id": "junior_doctor_1", "quote": "Do you have sugar?"}]},
             "ambiguities": {}}
    case = _run(reply, tmp_path)["cases"][0]
    assert case["hallucinated_fields"] == []
    assert "dm" in case["ambiguities"]


def test_medication_scoring():
    field = {"type": "list", "item_fields": [{"key": "drug"}]}
    exp = [{"drug": ["levipil"], "strength": "500", "morning": True, "night": True, "duration": ["3 months"]}]
    good = [{"drug": "LEVIPIL 500MG", "morning": True, "afternoon": False, "evening": False, "night": True,
             "duration": "3 months"}]
    assert score_field(exp, good, field)[0] == 1.0
    wrong_timing = [dict(good[0], night=False)]
    assert 0.5 < score_field(exp, wrong_timing, field)[0] < 1.0
    s, notes, extra = score_field(exp, good + [{"drug": "Dolo 650"}], field)
    assert extra == 1


def test_every_case_file_is_valid():
    from services import template_service
    for case in run_eval.load_cases(None):
        template = template_service.load_template(case["template_id"])
        keys = {f["key"] for f in template_service.iter_fields(template)}
        assert set(case["expected"]) <= keys, case["id"]
        assert set(case.get("optional", [])) <= keys, case["id"]
        from services import term_service
        names = {c["term"] for c in (term_service._cand(t) for t in term_service.term_ids())}
        assert set(case.get("expected_terms", [])) <= names, case["id"]
        for role, lines in case["transcripts"].items():
            assert role in run_eval.ROLE_ORDER
            assert all(l.get("original") and l.get("translated") for l in lines)


def test_export_signed_builds_a_scorable_case():
    from types import SimpleNamespace
    from eval.export_signed import build_case
    note = SimpleNamespace(
        id="abcdef12-0000-0000-0000-000000000000", visit_date="2026-12-04",
        template_id="neurology_initial_assessment",
        field_values={"bp": "130/80", "dm": True, "ht": None, "present_complaints": "Headache 2 days",
                      "medications": [{"drug": "LEVIPIL 500MG", "morning": True, "night": True, "duration": "1 month"}],
                      "tests": ["EEG"]},
    )
    session = SimpleNamespace(nurse_transcript=[{"original": "BP 130/80", "translated": "BP 130/80"}],
                              junior_transcript=None,
                              transcript=[{"original": "x", "translated": "Start Levipil 500 BD"}])
    case = build_case(note, [session])
    assert case["expected"]["bp"] == "130/80" and case["expected"]["dm"] is True
    assert "ht" not in case["expected"]
    assert case["expected"]["medications"][0]["drug"] == ["levipil"]
    assert case["expected"]["medications"][0]["strength"] == "500"
    assert "present_complaints" in case["optional"]
    assert set(case["transcripts"]) == {"nurse", "senior_doctor"}
