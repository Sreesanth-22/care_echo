"""Step 4 tables (recordings, transcript_versions) against a real database,
like test_phase1_db (TEST_DATABASE_URL)."""
import uuid

import pytest
from sqlalchemy import text

from tests.test_phase1_db import (  # noqa: F401  (fixture + helpers)
    TEST_DB, client, _session, _draft, _sign, _sql, pytestmark,
)


def _add_take(client, sid, note_id=None, role="junior_doctor", take_no=1, lines=None):
    from models.recording import Recording, TranscriptVersion
    db = client.Local()
    try:
        rec = Recording(session_id=uuid.UUID(sid), note_id=uuid.UUID(note_id) if note_id else None,
                        role=role, take_no=take_no, status="finished")
        db.add(rec)
        db.flush()
        ver = TranscriptVersion(recording_id=rec.id, version_no=1, source="live",
                                lines=lines or [{"original": "a", "translated": "a"}])
        db.add(ver)
        db.commit()
        return str(rec.id), str(ver.id)
    finally:
        db.close()


def test_transcript_versions_can_never_change(client):
    from models.recording import TranscriptVersion, TranscriptVersionLocked
    sid = _session(client)
    _, vid = _add_take(client, sid)

    db = client.Local()
    try:
        ver = db.get(TranscriptVersion, uuid.UUID(vid))
        ver.lines = []
        with pytest.raises(TranscriptVersionLocked):
            db.flush()
        db.rollback()
        db.delete(db.get(TranscriptVersion, uuid.UUID(vid)))
        with pytest.raises(TranscriptVersionLocked):
            db.flush()
        db.rollback()
    finally:
        db.close()

    # The database refuses too, whatever writes to it.
    for stmt in ("UPDATE transcript_versions SET lines = '[]'::jsonb",
                 "DELETE FROM transcript_versions"):
        with pytest.raises(Exception, match="kept forever"):
            with client.engine.begin() as conn:
                conn.execute(text(stmt))
    assert _sql(client, "SELECT lines FROM transcript_versions")[0][0][0]["original"] == "a"


def test_a_consultation_with_recordings_cannot_be_deleted(client):
    sid = _session(client)
    _add_take(client, sid)
    with pytest.raises(Exception, match="foreign key"):
        with client.engine.begin() as conn:
            conn.execute(text("DELETE FROM sessions WHERE id = :i"), {"i": sid})


def test_one_take_number_per_role(client):
    sid = _session(client)
    _add_take(client, sid, take_no=1)
    _add_take(client, sid, role="nurse", take_no=1)       # other role: fine
    with pytest.raises(Exception, match="uq_recording_take"):
        _add_take(client, sid, take_no=1)


def test_recordings_follow_their_visit_when_the_uhid_merges_notes(client):
    a = _session(client, uhid="M1")
    b = _session(client, uhid="M2", role="NURSE")
    note_a = _draft(client, a, field_values={"findings": "x"}).json()["note_id"]
    note_b = _draft(client, b, field_values={"bp": "120/80"}).json()["note_id"]
    rec, _ = _add_take(client, a, note_id=note_a)

    moved = _draft(client, a, field_values={"findings": "y"}, uhid="M2")
    assert moved.status_code == 200, moved.text
    assert moved.json()["note_id"] == note_b
    assert str(_sql(client, "SELECT note_id FROM recordings WHERE id = :i", i=rec)[0][0]) == note_b


def test_signed_copy_keeps_sources_and_who(client):
    sid = _session(client, role="SENIOR_DOCTOR")
    note_id = _draft(client, sid, field_values={"findings": "Normal"}).json()["note_id"]
    assert _sign(client, sid, findings="Normal").status_code == 200
    row = _sql(client, "SELECT created_by, source_map, conflicts FROM note_versions WHERE note_id = :i",
               i=note_id)[0]
    assert row[0] and row[1] is not None and row[2] == {}


# --- Step 5: each Start is a take; a reconnect joins it; Stop adds a version --

def _stream(monkeypatch, tmp_path, sid, said, take_key, role="junior_doctor"):
    """One live connection on the real database, with a fake ASR."""
    import asyncio
    from types import SimpleNamespace
    import routers.stream_router as stream_router
    from services import audio_archive

    class _ASR:
        def __init__(self):
            self._done = asyncio.Event()
        async def connect(self): pass
        async def send_audio(self, data): pass
        async def pause(self): pass
        async def resume(self): pass
        async def close(self): pass
        async def finish(self): self._done.set()
        async def events(self):
            for t in said:
                yield SimpleNamespace(type="final", original=t, translated=t, speaker="1",
                                      message=None, debug=None)
            await self._done.wait()
            yield SimpleNamespace(type="finished")

    provider = SimpleNamespace(name="fake",
                               capabilities=SimpleNamespace(supports_native_translation=True),
                               create_session=lambda cfg: _ASR())
    monkeypatch.setattr(stream_router, "get_realtime_asr", lambda name=None: provider)
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)

    async def fake_finalize(path):
        return path if path.stat().st_size else None
    monkeypatch.setattr(stream_router.audio_archive, "finalize", fake_finalize)

    class _WS:
        query_params = {"type": role, "take": take_key}
        def __init__(self):
            self.sent, self._audio = [], False
        async def accept(self): pass
        async def close(self, code=1000, reason=None): pass
        async def send_json(self, data): self.sent.append(data)
        async def receive(self):
            if not self._audio:
                self._audio = True
                return {"type": "websocket.receive", "bytes": b"\x01\x00" * 50}
            while sum(1 for m in self.sent if m.get("type") == "transcript") < len(said):
                await asyncio.sleep(0.005)
            return {"type": "websocket.disconnect"}

    ws = _WS()
    asyncio.run(stream_router.audio_stream(ws, sid))
    return ws


def _takes(client, sid, role="junior_doctor"):
    return _sql(client, """
        SELECT r.take_no, r.take_key, r.status, jsonb_array_length(r.audio_files),
               (SELECT json_agg(json_build_object('no', v.version_no, 'src', v.source, 'lines', v.lines)
                                ORDER BY v.version_no)
                FROM transcript_versions v WHERE v.recording_id = r.id)
        FROM recordings r WHERE r.session_id = :s AND r.role = :r ORDER BY r.take_no""", s=sid, r=role)


def _texts(lines):
    return [l["original"] for l in lines]


def test_each_start_is_a_new_take_and_a_reconnect_joins_it(client, monkeypatch, tmp_path):
    sid = _session(client)
    _stream(monkeypatch, tmp_path, sid, ["one a", "one b"], "keyone")
    _stream(monkeypatch, tmp_path, sid, ["two a"], "keytwo")
    _stream(monkeypatch, tmp_path, sid, ["two b"], "keytwo")       # network drop, same take

    takes = _takes(client, sid)
    assert [(t[0], t[1], t[2]) for t in takes] == [(1, "keyone", "recording"), (2, "keytwo", "recording")]
    assert takes[1][3] == 2                                        # two audio pieces for take 2
    one, two = takes[0][4], takes[1][4]
    assert _texts(one[-1]["lines"]) == ["one a", "one b"]
    assert [v["src"] for v in two] == ["live", "live"]
    assert _texts(two[0]["lines"]) == ["two a"]
    assert _texts(two[-1]["lines"]) == ["two a", "two b"]          # take 2 only, after the drop
    role_lines = _sql(client, "SELECT junior_transcript FROM sessions WHERE id = :s", s=sid)[0][0]
    assert _texts(role_lines) == ["one a", "one b", "two a", "two b"]


def test_stop_adds_the_batch_version_and_finishes_the_take(client, monkeypatch, tmp_path):
    import routers.batch_router as batch_router
    from services import audio_archive

    sid = _session(client)
    _stream(monkeypatch, tmp_path, sid, ["one a"], "keyone")
    _stream(monkeypatch, tmp_path, sid, ["two live"], "keytwo")

    async def fake_transcribe(audio_bytes, file_format="wav", department=None):
        return [{"original": "two batch", "translated": "two batch"}]
    monkeypatch.setattr(batch_router, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(batch_router.router)
    res = TestClient(app).post("/api/batch/transcribe", data={
        "session_id": sid, "type": "junior_doctor", "base_count": "1", "take": "keytwo"},
        files={"audio": ("recording.webm", b"x" * 100, "audio/webm")})
    assert res.status_code == 200, res.text
    assert _texts(res.json()["transcript"]) == ["one a", "two batch"]

    takes = _takes(client, sid)
    assert takes[0][2] == "recording"                              # take 1 never stopped
    two = takes[1]
    assert two[2] == "finished" and two[3] == 2                    # live piece + full copy
    assert [(v["src"], _texts(v["lines"])) for v in two[4]] == [
        ("live", ["two live"]), ("batch", ["two batch"])]          # live kept, batch added


def test_stop_with_nothing_recognised_keeps_live_and_finishes(client, monkeypatch, tmp_path):
    import routers.batch_router as batch_router
    from services import audio_archive
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    sid = _session(client)
    _stream(monkeypatch, tmp_path, sid, ["live only"], "keyone")

    async def nothing(audio_bytes, file_format="wav", department=None):
        return []
    monkeypatch.setattr(batch_router, "transcribe_audio", nothing)
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    app = FastAPI()
    app.include_router(batch_router.router)
    res = TestClient(app).post("/api/batch/transcribe", data={
        "session_id": sid, "type": "junior_doctor", "base_count": "0", "take": "keyone"},
        files={"audio": ("recording.webm", b"x", "audio/webm")})
    assert res.status_code == 200
    take = _takes(client, sid)[0]
    assert take[2] == "finished"
    assert [v["src"] for v in take[4]] == ["live"]


# --- Steps 6-8: one note from all takes, conflicts, versions ------------------

def _draft_cycle(client, monkeypatch, sid, role, reply):
    import asyncio, json
    from services import continuous_draft_service as cds
    from services.session_service import get_session

    async def fake_generate(system, user, json_mode=True, max_tokens=900):
        return json.dumps(reply)
    monkeypatch.setattr(cds.llm_service, "generate", fake_generate)
    db = client.Local()
    try:
        session = get_session(db, sid)
        return asyncio.run(cds.generate_continuous_draft(db, session, role))
    finally:
        db.close()


def _stop(client, monkeypatch, tmp_path, sid, take, base, role="nurse", said=None):
    import routers.batch_router as batch_router
    from services import audio_archive
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    async def same(audio_bytes, file_format="wav", department=None):
        return [{"original": t, "translated": t} for t in (said or [])]
    monkeypatch.setattr(batch_router, "transcribe_audio", same)
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    app = FastAPI()
    app.include_router(batch_router.router)
    res = TestClient(app).post("/api/batch/transcribe", data={
        "session_id": sid, "type": role, "base_count": str(base), "take": take},
        files={"audio": ("recording.webm", b"x", "audio/webm")})
    assert res.status_code == 200, res.text


def test_two_takes_disagree_raise_a_conflict_that_blocks_signing(client, monkeypatch, tmp_path):
    from config import APPROVAL_PIN
    nurse = _session(client, uhid="C1", role="NURSE")
    _stream(monkeypatch, tmp_path, nurse, ["BP is 130/80"], "nurseone", role="nurse")
    _stop(client, monkeypatch, tmp_path, nurse, "nurseone", 0, said=["BP is 130/80"])
    first = _draft_cycle(client, monkeypatch, nurse, "nurse", {
        "field_values": {"bp": "130/80"},
        "source_map": {"bp": [{"segment_id": "nurse_0", "quote": "130/80"}]}})
    assert first["field_values"]["bp"] == "130/80"
    note_id = first["note_id"]
    # the finished take, read in full, leaves a note version
    kinds = [r[0] for r in _sql(client, "SELECT reason FROM note_versions WHERE note_id = :n ORDER BY version_no", n=note_id)]
    assert kinds == ["take finished: nurse take 1"]

    _stream(monkeypatch, tmp_path, nurse, ["BP rechecked 140/90"], "nursetwo", role="nurse")
    second = _draft_cycle(client, monkeypatch, nurse, "nurse", {
        "field_values": {"bp": "140/90"},
        "source_map": {"bp": [{"segment_id": "nurse_1", "quote": "140/90"}]}})
    assert second["field_values"]["bp"] == "130/80"                 # kept until a clinician picks
    conflict = second["conflicts"]["bp"]
    assert conflict["status"] == "open"
    assert [(c["value"], c["take"]) for c in conflict["candidates"]] == [("130/80", 1), ("140/90", 2)]

    # the senior doctor can't sign while it is open
    sr = _session(client, uhid="C1", role="SENIOR_DOCTOR")
    blocked = client.post("/api/notes/approve", json={"session_id": sr, "field_values": {}, "pin": APPROVAL_PIN})
    assert blocked.status_code == 409 and "BP" in blocked.json()["detail"].upper()

    picked = client.post("/api/notes/conflict-pick", json={"session_id": sr, "key": "bp", "choice": 1})
    assert picked.status_code == 200, picked.text
    body = picked.json()
    assert body["field_values"]["bp"] == "140/90" and "bp" in body["locked_fields"]
    assert body["conflicts"]["bp"]["status"] == "resolved"
    reasons = [r[0] for r in _sql(client, "SELECT reason FROM note_versions WHERE note_id = :n ORDER BY version_no", n=note_id)]
    assert reasons[-1] == "conflict picked: bp"

    signed = client.post("/api/notes/approve", json={"session_id": sr, "field_values": {}, "pin": APPROVAL_PIN})
    assert signed.status_code == 200, signed.text
    row = _sql(client, "SELECT field_values->>'bp', conflicts->'bp'->>'status' FROM note_versions "
                       "WHERE note_id = :n AND reason = 'signed'", n=note_id)[0]
    assert row == ("140/90", "resolved")


def test_stop_rereads_only_the_take_it_replaced(client, monkeypatch, tmp_path):
    nurse = _session(client, uhid="C2", role="NURSE")
    _stream(monkeypatch, tmp_path, nurse, ["pulse 80"], "nurseone", role="nurse")
    _draft_cycle(client, monkeypatch, nurse, "nurse", {"field_values": {"pulse": "80"},
        "source_map": {"pulse": [{"segment_id": "nurse_0", "quote": "80"}]}})
    _stream(monkeypatch, tmp_path, nurse, ["temp 98"], "nursetwo", role="nurse")
    _draft_cycle(client, monkeypatch, nurse, "nurse", {"field_values": {"temp": "98"},
        "source_map": {"temp": [{"segment_id": "nurse_1", "quote": "98"}]}})
    _stop(client, monkeypatch, tmp_path, nurse, "nursetwo", 1, said=["temperature 98.4"])

    seen = []
    import json
    from services import continuous_draft_service as cds
    async def spy(system, user, json_mode=True, max_tokens=900):
        seen.append(user)
        return json.dumps({"field_values": {}})
    monkeypatch.setattr(cds.llm_service, "generate", spy)
    import asyncio
    from services.session_service import get_session
    db = client.Local()
    try:
        asyncio.run(cds.generate_continuous_draft(db, get_session(db, nurse), "nurse"))
    finally:
        db.close()
    sent = seen[0].split("ENGLISH_TRANSCRIPT_SEGMENTS:")[1]
    assert "temperature 98.4" in sent                     # the replaced take is read again
    unread = sent.strip().splitlines()
    assert unread[-1].endswith("temperature 98.4") and len(unread) == 2   # take 1 only as context


def test_takes_list_with_versions(client, monkeypatch, tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import recording_router
    sid = _session(client)
    _stream(monkeypatch, tmp_path, sid, ["one"], "keyone")
    _stream(monkeypatch, tmp_path, sid, ["two"], "keytwo")
    app = FastAPI()
    app.include_router(recording_router.router)
    c = TestClient(app)
    takes = c.get("/api/recordings", params={"session_id": sid, "role": "junior_doctor"}).json()["takes"]
    assert [t["take_no"] for t in takes] == [1, 2]
    assert takes[1]["versions"][0]["lines"][0]["original"] == "two"
    assert takes[0]["audio"][0]["playable"] is False        # raw .pcm in tests (no ffmpeg)
    assert c.get(f"/api/recordings/{takes[0]['id']}/audio/0").status_code in (404, 415)
    assert c.get(f"/api/recordings/{takes[0]['id']}/audio/9").status_code == 404


def test_full_visit_nurse_junior_senior_several_takes(client, monkeypatch, tmp_path):
    """Nurse, Jr. and Sr. each record more than once on one visit."""
    from config import APPROVAL_PIN
    nurse = _session(client, uhid="V1", role="NURSE")
    jr = _session(client, uhid="V1", role="JUNIOR_DOCTOR")
    sr = _session(client, uhid="V1", role="SENIOR_DOCTOR")

    def say(sid, role, key, text, fields, seg):
        _stream(monkeypatch, tmp_path, sid, [text], key, role=role)
        return _draft_cycle(client, monkeypatch, sid, role, {
            "field_values": fields,
            "source_map": {k: [{"segment_id": seg, "quote": text}] for k in fields}})

    say(nurse, "nurse", "n1", "BP 130/80, pulse 78", {"bp": "130/80", "pulse": "78"}, "nurse_0")
    say(nurse, "nurse", "n2", "pulse 78 again", {"pulse": "78 bpm"}, "nurse_1")          # agrees
    say(jr, "junior_doctor", "j1", "BP I got 150/90", {"bp": "150/90"}, "junior_doctor_0")  # nurse vs Jr.
    say(jr, "junior_doctor", "j1b", "admission reason fits", {"admission_reason": "Seizure"}, "junior_doctor_1")
    r = say(sr, "senior_doctor", "s1", "admit for status", {"admission_reason": "Status epilepticus"},
            "senior_doctor_0")                                                             # Sr. over Jr.
    assert r["field_values"]["admission_reason"] == "Status epilepticus"
    r = say(jr, "junior_doctor", "j2", "reason was seizure", {"admission_reason": "Seizure"},
            "junior_doctor_2")                                                             # Jr. after Sr.
    open_c = {k: c for k, c in r["conflicts"].items() if not k.startswith("_") and c["status"] == "open"}
    assert set(open_c) == {"bp", "admission_reason"}
    assert r["field_values"]["pulse"] == "78" and r["field_values"]["bp"] == "130/80"

    assert client.post("/api/notes/approve", json={
        "session_id": sr, "field_values": {}, "pin": APPROVAL_PIN}).status_code == 409
    assert client.post("/api/notes/conflict-pick", json={
        "session_id": sr, "key": "bp", "choice": None, "value": "140/85"}).status_code == 200
    assert client.post("/api/notes/conflict-pick", json={
        "session_id": sr, "key": "admission_reason", "choice": 0}).status_code == 200
    done = client.post("/api/notes/approve", json={"session_id": sr, "field_values": {}, "pin": APPROVAL_PIN})
    assert done.status_code == 200, done.text
    assert done.json()["field_values"]["bp"] == "140/85"
    assert done.json()["field_values"]["admission_reason"] == "Status epilepticus"
    takes = _sql(client, "SELECT count(*) FROM recordings r JOIN sessions s ON s.id = r.session_id WHERE s.uhid = 'V1'")[0][0]
    assert takes == 6
