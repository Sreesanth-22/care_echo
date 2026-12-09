"""Phase 1 database fixes, against a real PostgreSQL database.

Skipped unless TEST_DATABASE_URL points at a throwaway database migrated with
`alembic upgrade head`. Every table these tests touch is emptied first, so never
point it at real data.
"""
import os
import threading
import time
from datetime import date, datetime, timezone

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
    c.Local = Local
    return c


def _session(client, uhid="P1", role="JUNIOR_DOCTOR"):
    res = client.post("/api/sessions", json={
        "uhid": uhid, "username": "ABITHA S", "role": role, "template_id": TEMPLATE,
        "department": "Neurology"})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _draft(client, sid, **kw):
    return client.post("/api/notes/draft", json={"session_id": sid, "field_values": {}, **kw})


def _sign(client, sid, **fields):
    from config import APPROVAL_PIN
    return client.post("/api/notes/approve", json={
        "session_id": sid, "field_values": fields, "pin": APPROVAL_PIN})


def _sql(client, q, **p):
    from sqlalchemy import text
    with client.engine.begin() as conn:
        return conn.execute(text(q), p).fetchall()


# --- Signing freezes the note and keeps what was signed ---------------------

def test_signing_freezes_the_note_and_keeps_a_copy(client):
    sid = _session(client, role="SENIOR_DOCTOR")
    note_id = _draft(client, sid, field_values={"findings": "Normal"}).json()["note_id"]
    assert _sign(client, sid, findings="Normal tone").status_code == 200

    rows = _sql(client, "SELECT status, signed_at FROM notes WHERE id = :i", i=note_id)
    assert rows[0][0] == "signed" and rows[0][1] is not None
    versions = _sql(client, "SELECT version_no, field_values, signed_role FROM note_versions WHERE note_id = :i", i=note_id)
    assert len(versions) == 1
    assert versions[0][0] == 1 and versions[0][2] == "SENIOR_DOCTOR"
    assert versions[0][1]["findings"] == "Normal tone"

    # Every way of writing to it is refused with a message a clinician can read.
    edit = _draft(client, sid, field_values={"findings": "changed"})
    assert edit.status_code == 409 and "signed" in edit.json()["detail"]
    pick = client.post("/api/notes/term-pick", json={
        "session_id": sid, "field": "findings", "span_key": "x", "keep": True})
    assert pick.status_code == 409
    assert _sign(client, sid, findings="again").status_code == 409
    move = client.patch(f"/api/sessions/{sid}", json={"uhid": "P999"})
    assert move.status_code == 409
    assert client.get(f"/api/sessions/{sid}").json()["uhid"] == "P1"

    # Nothing changed, and there is still exactly one signed copy.
    cur = client.get("/api/notes/current", params={"uhid": "P1", "template_id": TEMPLATE, "session_id": sid})
    assert cur.json()["field_values"]["findings"] == "Normal tone"
    assert len(_sql(client, "SELECT 1 FROM note_versions WHERE note_id = :i", i=note_id)) == 1


def test_live_draft_skips_a_signed_note_quietly(client):
    sid = _session(client, role="SENIOR_DOCTOR")
    _draft(client, sid, field_values={"findings": "Normal"})
    _sign(client, sid)
    res = client.post("/api/notes/continuous-draft", json={
        "session_id": sid, "role": "senior_doctor",
        "transcript_lines": [{"original": "BP is 120 by 80", "translated": "BP is 120 by 80"}]})
    assert res.status_code == 200, res.text
    assert res.json()["draft_status"] == "signed"


def test_database_refuses_any_other_write_to_a_signed_note(client):
    from models.note import Note
    from services.note_service import NoteLocked
    sid = _session(client, role="SENIOR_DOCTOR")
    note_id = _draft(client, sid, field_values={"findings": "Normal"}).json()["note_id"]
    _sign(client, sid)
    db = client.Local()
    try:
        note = db.get(Note, note_id)
        note.field_values = {"findings": "sneaky"}
        with pytest.raises(NoteLocked):
            db.commit()
        db.rollback()
        note = db.get(Note, note_id)
        note.source_map = {"findings": []}      # bookkeeping is still allowed
        db.commit()
    finally:
        db.close()


def test_notes_signed_before_this_change_stay_editable(client):
    sid = _session(client, role="SENIOR_DOCTOR")
    note_id = _draft(client, sid, field_values={"findings": "old"}).json()["note_id"]
    # As an old signed note looks after the migration: approvals, status draft.
    _sql(client, """UPDATE notes SET approvals = '{"SENIOR_DOCTOR": {"by": "Dr A", "at": "2026-12-01T10:00:00+05:30"}}'::jsonb
                    WHERE id = :i RETURNING id""", i=note_id)
    res = _draft(client, sid, field_values={"findings": "corrected"})
    assert res.status_code == 200, res.text
    assert res.json()["field_values"]["findings"] == "corrected"


def test_a_new_visit_after_sign_off_gets_its_own_note(client):
    first = _session(client, uhid="P2", role="SENIOR_DOCTOR")
    signed_id = _draft(client, first, field_values={"findings": "a"}).json()["note_id"]
    _sign(client, first)
    later = _session(client, uhid="P2", role="JUNIOR_DOCTOR")
    res = _draft(client, later, field_values={"findings": "evening review"})
    assert res.status_code == 200, res.text
    assert res.json()["note_id"] != signed_id


# --- UHID correction keeps everything -------------------------------------

def test_uhid_merge_keeps_every_part_of_both_notes(client):
    nurse = _session(client, uhid="P20", role="NURSE")
    target_id = _draft(client, nurse, field_values={"bp": "130/80"}, edited_fields=["bp"]).json()["note_id"]
    assert client.post("/api/notes/approve", json={"session_id": nurse, "field_values": {"bp": "130/80"}}).status_code == 200

    jr = _session(client, uhid="P21", role="JUNIOR_DOCTOR")
    source_id = _draft(client, jr, field_values={"findings": "Ptosis"}, role="junior_doctor",
                       edited_fields=["findings"]).json()["note_id"]
    assert client.post("/api/notes/approve", json={"session_id": jr, "field_values": {"findings": "Ptosis"}}).status_code == 200
    _sql(client, """UPDATE notes SET source_map = '{"findings": [{"segment_id": "jr-1"}]}'::jsonb,
                    ambiguities = '{"plan": {"message": "Dose?"}}'::jsonb,
                    draft_progress = '{"junior_doctor": {"upto": 4, "last": "x"}}'::jsonb,
                    term_picks = '{"findings": {"ptosis": {"keep": true}}}'::jsonb
                    WHERE id = :i RETURNING id""", i=source_id)
    _sql(client, """UPDATE notes SET term_picks = '{"findings": {"other": {"keep": true}}}'::jsonb
                    WHERE id = :i RETURNING id""", i=target_id)

    res = _draft(client, jr, field_values={}, uhid="P20", role="junior_doctor")
    assert res.status_code == 200, res.text
    assert res.json()["note_id"] == target_id

    row = _sql(client, """SELECT field_values, locked_fields, approvals, jr_field_values, source_map,
                                 ambiguities, draft_progress, term_picks, session_ids
                            FROM notes WHERE id = :i""", i=target_id)[0]
    fv, locked, approvals, jr_vals, smap, amb, prog, picks, sids = row
    assert fv["bp"] == "130/80" and fv["findings"] == "Ptosis"
    assert {"bp", "findings"} <= set(locked)
    assert {"NURSE", "JUNIOR_DOCTOR"} <= set(approvals)
    assert jr_vals.get("findings") == "Ptosis"
    assert smap["findings"] == [{"segment_id": "jr-1"}]
    assert amb["plan"]["message"] == "Dose?"
    assert prog["junior_doctor"]["upto"] == 4
    assert set(picks["findings"]) == {"ptosis", "other"}
    assert {nurse, jr} <= set(sids)
    assert not _sql(client, "SELECT 1 FROM notes WHERE id = :i", i=source_id)


def test_uhid_move_onto_a_signed_note_does_not_merge_into_it(client):
    sr = _session(client, uhid="P30", role="SENIOR_DOCTOR")
    signed_id = _draft(client, sr, field_values={"findings": "a"}).json()["note_id"]
    _sign(client, sr)
    jr = _session(client, uhid="P31", role="JUNIOR_DOCTOR")
    mine = _draft(client, jr, field_values={"findings": "b"}).json()["note_id"]
    res = _draft(client, jr, uhid="P30")
    assert res.status_code == 200 and res.json()["note_id"] == mine
    signed = _sql(client, "SELECT field_values FROM notes WHERE id = :i", i=signed_id)[0][0]
    assert signed["findings"] == "a"


# --- Two roles starting the same visit at once ------------------------------

def test_simultaneous_first_drafts_share_one_note(client):
    from services import note_service, session_service

    a_sid = _session(client, uhid="P40", role="NURSE")
    b_sid = _session(client, uhid="P40", role="JUNIOR_DOCTOR")

    db_a, db_b = client.Local(), client.Local()
    result = {}
    try:
        a = note_service.get_or_create_note_for_session(db_a, session_service.get_session(db_a, a_sid))
        # A has inserted but not committed. B now tries the same visit; it must
        # wait for A, then use A's note instead of failing on the unique index.
        def b_runs():
            try:
                n = note_service.get_or_create_note_for_session(db_b, session_service.get_session(db_b, b_sid))
                db_b.commit()
                result["b"] = str(n.id)
            except Exception as e:      # pragma: no cover - the failure we fixed
                result["error"] = e
        t = threading.Thread(target=b_runs)
        t.start()
        time.sleep(0.5)
        assert t.is_alive(), "B should be waiting for A's insert"
        db_a.commit()
        t.join(5)
        assert "error" not in result, result.get("error")
        assert result["b"] == str(a.id)
    finally:
        db_a.close()
        db_b.close()


# --- Visit date follows India time ------------------------------------------

def test_visit_date_is_the_indian_date_not_the_server_date(monkeypatch):
    from services import clock

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            # 00:30 IST on 5 Dec is still 4 Dec in UTC.
            return datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(clock, "datetime", Frozen)
    assert clock.today() == date(2026, 12, 5)
    assert clock.now().utcoffset().total_seconds() == 5.5 * 3600
