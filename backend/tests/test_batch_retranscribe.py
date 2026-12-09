from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.batch_router as batch_router
from services import audio_archive
from services.asr.soniox_provider import _parse_batch_tokens


class _DummyQuery:
    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return None


class _DummyDB:
    def query(self, *args, **kwargs):
        return _DummyQuery()

    def add(self, obj):
        pass

    def commit(self):
        pass

    def refresh(self, obj):
        pass

    def close(self):
        pass


def test_retranscribe_stored_pcm_and_wav_for_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)

    pcm_file = tmp_path / "sess_junior.pcm"
    pcm_file.write_bytes(b"\x01\x00" * 1600)

    wav_file = tmp_path / "sess_doctor.wav"
    wav_file.write_bytes(batch_router._wrap_pcm_as_wav(b"\x02\x00" * 1600))

    sess = SimpleNamespace(
        id="11111111-1111-1111-1111-111111111111",
        uhid="UHID-TEST-1",
        username="doc",
        role="SENIOR_DOCTOR",
        template_id="neurology_initial_assessment",
        department="Neurology",
        status="started",
        audio_path=str(wav_file),
        junior_audio_path=str(pcm_file),
        nurse_audio_path=None,
        transcript=None,
        junior_transcript=None,
        nurse_transcript=None,
    )

    dummy_db = _DummyDB()
    monkeypatch.setattr(batch_router, "get_db", lambda: iter([dummy_db]))
    monkeypatch.setattr(batch_router, "get_session", lambda db, sid: sess if sid == sess.id else None)

    saved_calls = []

    def fake_save_transcript(db, session_id, lines, role="senior_doctor"):
        saved_calls.append((session_id, lines, role))

    seen_stt_calls = []

    async def fake_transcribe_audio(audio_bytes, file_format="wav", department=None):
        seen_stt_calls.append((file_format, len(audio_bytes), department))
        return [{"original": "நெஞ்சு வலி", "translated": "chest pain"}]

    monkeypatch.setattr(batch_router, "save_transcript", fake_save_transcript)
    monkeypatch.setattr(batch_router, "transcribe_audio", fake_transcribe_audio)

    app = FastAPI()
    app.include_router(batch_router.router)
    client = TestClient(app)

    # 1. Re-transcribe junior_doctor stored .pcm -> wrapped as .wav
    res_jr = client.post(
        "/api/batch/retranscribe",
        data={"session_id": sess.id, "type": "junior_doctor"},
    )
    assert res_jr.status_code == 200
    body_jr = res_jr.json()
    assert body_jr["english_text"] == "chest pain"
    assert body_jr["verbatim_text"] == "நெஞ்சு வலி"
    assert seen_stt_calls[-1][0] == "wav"
    assert saved_calls[-1] == (sess.id, [{"original": "நெஞ்சு வலி", "translated": "chest pain"}], "junior_doctor")

    # 2. Re-transcribe senior_doctor stored .wav
    res_sr = client.post(
        "/api/batch/retranscribe",
        data={"session_id": sess.id, "type": "senior_doctor"},
    )
    assert res_sr.status_code == 200
    assert saved_calls[-1] == (sess.id, [{"original": "நெஞ்சு வலி", "translated": "chest pain"}], "senior_doctor")
    assert sess.status == "transcribed"

    # 3. Missing stored recording returns 404
    res_nurse = client.post(
        "/api/batch/retranscribe",
        data={"session_id": sess.id, "type": "nurse"},
    )
    assert res_nurse.status_code == 404


def test_parse_batch_tokens_segments_by_translation_and_speaker():
    tokens = [
        SimpleNamespace(text="அவருக்கு ", translation_status="original", speaker="2", is_final=True),
        SimpleNamespace(text="நெஞ்சு வலி.", translation_status="original", speaker="2", is_final=True),
        SimpleNamespace(text="He has ", translation_status="translation", speaker=None, is_final=True),
        SimpleNamespace(text="chest pain.", translation_status="translation", speaker=None, is_final=True),
        SimpleNamespace(text="Take ", translation_status="none", speaker="1", language="en", is_final=True),
        SimpleNamespace(text="Aspirin.", translation_status="none", speaker="1", language="en", is_final=True),
    ]
    lines = _parse_batch_tokens(tokens)
    assert len(lines) == 2
    assert lines[0] == {
        "type": "final",
        "original": "அவருக்கு நெஞ்சு வலி.",
        "translated": "He has chest pain.",
        "speaker": "2",
    }
    assert lines[1] == {
        "type": "final",
        "original": "Take Aspirin.",
        "translated": "Take Aspirin.",
        "speaker": "1",
    }


def test_transcription_failure_returns_402_or_502_not_500(tmp_path, monkeypatch):
    """A Soniox failure must reach the client as 402 (no credit) or 502, not a
    bare 500. The handler used to call type(e) while a parameter named `type`
    hid the builtin, so the error path itself crashed."""
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    wav_file = tmp_path / "sess_doctor.wav"
    wav_file.write_bytes(batch_router._wrap_pcm_as_wav(b"\x02\x00" * 1600))

    sess = SimpleNamespace(
        id="22222222-2222-2222-2222-222222222222", uhid="U2", username="doc",
        role="SENIOR_DOCTOR", template_id="neurology_initial_assessment",
        department="Neurology", status="started", audio_path=str(wav_file),
        junior_audio_path=None, nurse_audio_path=None,
    )
    monkeypatch.setattr(batch_router, "get_db", lambda: iter([_DummyDB()]))
    monkeypatch.setattr(batch_router, "get_session", lambda db, sid: sess)

    messages = iter(["Account balance exhausted", "upstream timeout"])

    async def failing_transcribe(audio_bytes, file_format="wav", department=None):
        raise RuntimeError(next(messages))

    monkeypatch.setattr(batch_router, "transcribe_audio", failing_transcribe)

    app = FastAPI()
    app.include_router(batch_router.router)
    client = TestClient(app, raise_server_exceptions=False)

    first = client.post("/api/batch/retranscribe", data={"session_id": sess.id, "type": "senior_doctor"})
    assert first.status_code == 402
    second = client.post("/api/batch/retranscribe", data={"session_id": sess.id, "type": "senior_doctor"})
    assert second.status_code == 502
