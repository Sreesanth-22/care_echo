"""Route-level tests against a real PostgreSQL database.

Skipped unless TEST_DATABASE_URL points at a throwaway database that has been
migrated with `alembic upgrade head`. Every table these tests touch is emptied
first, so never point it at real data.

    set TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5432/care_echo_test
    pytest tests/test_note_routes_db.py
"""
import os
from datetime import date, timedelta

import pytest

TEST_DB = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

TEMPLATE = "neurology_initial_assessment"


@pytest.fixture()
def client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    import database
    from routers import note_router, session_router

    engine = create_engine(TEST_DB)
    Local = sessionmaker(bind=engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET note_id = NULL"))
        # TRUNCATE: transcript versions refuse DELETE (insert only).
        conn.execute(text("TRUNCATE transcript_versions, recordings, note_versions"))
        conn.execute(text("DELETE FROM note_versions"))
        conn.execute(text("DELETE FROM notes"))
        conn.execute(text("DELETE FROM sessions"))

    def get_db():
        db = Local()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(session_router.router)
    app.include_router(note_router.router)
    app.dependency_overrides[database.get_db] = get_db
    note_router.SessionLocal = Local
    c = TestClient(app)
    c.engine = engine
    return c


def _new_session(client, uhid="KGH1", role="JUNIOR_DOCTOR"):
    res = client.post("/api/sessions", json={
        "uhid": uhid, "username": "ABITHA S", "role": role, "template_id": TEMPLATE,
        "department": "Neurology",
    })
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _age_note(client, days):
    from sqlalchemy import text
    with client.engine.begin() as conn:
        conn.execute(text("UPDATE notes SET visit_date = :d"), {"d": date.today() - timedelta(days=days)})


def test_a_consultation_keeps_its_note_after_the_date_changes(client):
    sid = _new_session(client)
    res = client.post("/api/notes/draft", json={
        "session_id": sid, "field_values": {"present_complaints": "Headache for 3 days"},
        "role": "junior_doctor", "edited_fields": ["present_complaints"],
    })
    assert res.status_code == 200, res.text
    note_id = res.json()["note_id"]

    _age_note(client, 1)        # it is now the next day

    cur = client.get("/api/notes/current", params={"uhid": "KGH1", "template_id": TEMPLATE, "session_id": sid})
    assert cur.json()["note_id"] == note_id
    assert cur.json()["field_values"]["present_complaints"] == "Headache for 3 days"

    # An edit the next day goes to the same note, not a new empty one.
    res = client.post("/api/notes/draft", json={
        "session_id": sid, "field_values": {"findings": "Normal"}, "role": "junior_doctor",
    })
    assert res.json()["note_id"] == note_id
    assert res.json()["field_values"]["present_complaints"] == "Headache for 3 days"

    pdf = client.get("/api/notes/pdf", params={"uhid": "KGH1", "template_id": TEMPLATE, "session_id": sid})
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    # The dashboard's badge (no session given) finds the latest note too.
    status = client.get("/api/notes/status", params={"uhid": "KGH1", "template_id": TEMPLATE})
    assert status.json()["exists"] is True


def test_a_saved_edit_is_locked_in_the_same_save(client):
    sid = _new_session(client)
    res = client.post("/api/notes/draft", json={
        "session_id": sid, "field_values": {"findings": "Left hemiparesis"},
        "role": "junior_doctor", "edited_fields": ["findings"],
    })
    body = res.json()
    assert body["field_values"]["findings"] == "Left hemiparesis"
    assert "findings" in body["locked_fields"]


def test_wrong_pin_changes_nothing(client):
    sid = _new_session(client, uhid="KGH2", role="SENIOR_DOCTOR")
    client.post("/api/notes/draft", json={"session_id": sid, "field_values": {"findings": "x"}})
    res = client.post("/api/notes/approve", json={
        "session_id": sid, "field_values": {"findings": "x"}, "uhid": "KGH999", "pin": "0000",
    })
    assert res.status_code == 403
    assert client.get(f"/api/sessions/{sid}").json()["uhid"] == "KGH2"


def test_sign_off_with_pin_records_approval(client):
    from config import APPROVAL_PIN
    sid = _new_session(client, uhid="KGH3", role="SENIOR_DOCTOR")
    client.post("/api/notes/draft", json={"session_id": sid, "field_values": {"findings": "x"}})
    res = client.post("/api/notes/approve", json={
        "session_id": sid, "field_values": {"findings": "x"}, "pin": APPROVAL_PIN,
    })
    assert res.status_code == 200, res.text
    assert "SENIOR_DOCTOR" in res.json()["approvals"]


def test_correcting_the_uhid_moves_the_note_with_the_session(client):
    sid = _new_session(client, uhid="KGH4")
    note_id = client.post("/api/notes/draft", json={
        "session_id": sid, "field_values": {"findings": "x"}}).json()["note_id"]
    res = client.post("/api/notes/draft", json={
        "session_id": sid, "field_values": {"findings": "y"}, "uhid": "KGH5"})
    assert res.json()["note_id"] == note_id
    cur = client.get("/api/notes/current", params={"uhid": "KGH5", "template_id": TEMPLATE, "session_id": sid})
    assert cur.json()["field_values"]["findings"] == "y"


def test_two_roles_on_one_visit_share_the_note(client):
    nurse = _new_session(client, uhid="KGH6", role="NURSE")
    doctor = _new_session(client, uhid="KGH6", role="JUNIOR_DOCTOR")
    a = client.post("/api/notes/draft", json={"session_id": nurse, "field_values": {"bp": "130/80"}}).json()
    b = client.post("/api/notes/draft", json={"session_id": doctor, "field_values": {"findings": "x"}}).json()
    assert a["note_id"] == b["note_id"]
    assert b["field_values"]["bp"] == "130/80"


def test_unclear_term_blocks_sign_off_until_picked(client):
    from config import APPROVAL_PIN
    sid = _new_session(client, role="SENIOR_DOCTOR")
    res = client.post("/api/notes/draft", json={
        "session_id": sid, "role": "senior_doctor", "edited_fields": ["provisional_diagnosis"],
        "field_values": {"provisional_diagnosis": "Migrane without aura", "tests": ["EEG"]},
    })
    assert res.status_code == 200, res.text
    chips = res.json()["term_chips"]
    diag = chips["provisional_diagnosis"][0]
    assert diag["status"] == "ambiguous" and diag["span"] == "Migrane"
    assert chips["tests"][0]["term"] == "EEG"

    blocked = client.post("/api/notes/approve", json={"session_id": sid, "field_values": {}, "pin": APPROVAL_PIN})
    assert blocked.status_code == 409
    assert "Migrane" in blocked.json()["detail"]

    picked = client.post("/api/notes/term-pick", json={
        "session_id": sid, "field": "provisional_diagnosis", "span_key": diag["key"],
        "term_id": "neuro.diagnosis.migraine",
    })
    assert picked.status_code == 200, picked.text
    assert picked.json()["term_chips"]["provisional_diagnosis"][0]["status"] == "confirmed"
    # The pick stays with the note: it comes back when the form is reopened.
    cur = client.get("/api/notes/current", params={"uhid": "KGH1", "template_id": TEMPLATE, "session_id": sid})
    assert cur.json()["term_chips"]["provisional_diagnosis"][0]["term"] == "Migraine"

    signed = client.post("/api/notes/approve", json={"session_id": sid, "field_values": {}, "pin": APPROVAL_PIN})
    assert signed.status_code == 200, signed.text


def test_keep_as_said_and_unknown_term(client):
    sid = _new_session(client, role="SENIOR_DOCTOR")
    client.post("/api/notes/draft", json={
        "session_id": sid, "role": "senior_doctor", "edited_fields": ["findings"],
        "field_values": {"findings": "photofobia present"},
    })
    bad = client.post("/api/notes/term-pick", json={
        "session_id": sid, "field": "findings", "span_key": "photofobia", "term_id": "made.up"})
    assert bad.status_code == 400
    kept = client.post("/api/notes/term-pick", json={
        "session_id": sid, "field": "findings", "span_key": "photofobia", "keep": True})
    assert kept.json()["term_chips"]["findings"][0]["status"] == "kept"


def test_current_note_reports_transcript_lines_the_draft_has_not_read(client):
    """The form must be able to tell that the end of a recording never reached it
    (UAT 2026-12-07: the diagnosis, said last, was lost when the final draft failed)."""
    from sqlalchemy import text
    import json as _json

    sid = _new_session(client, uhid="KGH5")
    client.post("/api/notes/draft", json={"session_id": sid, "field_values": {"findings": "x"}})
    lines = [{"original": f"line {i}", "translated": f"line {i}"} for i in range(5)]
    with client.engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET junior_transcript = CAST(:t AS jsonb) WHERE id = :id"),
                     {"t": _json.dumps(lines), "id": sid})
        conn.execute(text("UPDATE notes SET draft_progress = CAST(:p AS jsonb)"),
                     {"p": _json.dumps({"junior_doctor": {"upto": 3, "last": "line 2"}})})

    params = {"uhid": "KGH5", "template_id": TEMPLATE, "session_id": sid}
    assert client.get("/api/notes/current", params=params).json()["draft_unread"] == {"junior_doctor": 2}

    with client.engine.begin() as conn:
        conn.execute(text("UPDATE notes SET draft_progress = CAST(:p AS jsonb)"),
                     {"p": _json.dumps({"junior_doctor": {"upto": 5, "last": "line 4"}})})
    assert client.get("/api/notes/current", params=params).json()["draft_unread"] == {}

    # Without a session (dashboard lookups) there is nothing to compare against.
    assert client.get("/api/notes/current", params={"uhid": "KGH5", "template_id": TEMPLATE}).json()["draft_unread"] == {}


def test_finish_draft_reads_the_rest_of_the_saved_transcript(client, monkeypatch):
    """Finish draft sends no lines: the server reads on from where the draft
    stopped in the saved transcript, and then reports nothing left."""
    from sqlalchemy import text
    import json as _json
    from services import llm_service

    sid = _new_session(client, uhid="KGH6")
    client.post("/api/notes/draft", json={"session_id": sid, "field_values": {"findings": "x"}})
    lines = [{"original": f"line {i}", "translated": f"line {i}"} for i in range(4)]
    lines.append({"original": "Probably migraine.", "translated": "Probably migraine."})
    with client.engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET junior_transcript = CAST(:t AS jsonb) WHERE id = :id"),
                     {"t": _json.dumps(lines), "id": sid})
        conn.execute(text("UPDATE notes SET draft_progress = CAST(:p AS jsonb)"),
                     {"p": _json.dumps({"junior_doctor": {"upto": 3, "last": "line 2"}})})

    sent = {}

    async def fake_generate(system, user, **kw):
        sent["user"] = user
        return _json.dumps({
            "field_values": {"provisional_diagnosis": "Migraine (probable)"},
            "source_map": {"provisional_diagnosis": [{"segment_id": "junior_doctor_4", "quote": "Probably migraine"}]},
        })
    monkeypatch.setattr(llm_service, "generate", fake_generate)

    res = client.post("/api/notes/continuous-draft", json={"session_id": sid, "role": "junior_doctor"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert "Probably migraine." in sent["user"]
    assert body["field_values"]["provisional_diagnosis"] == "Migraine (probable)"
    assert body["draft_unread"] == {}
