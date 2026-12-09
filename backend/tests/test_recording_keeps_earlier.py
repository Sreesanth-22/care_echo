"""A second recording for a role (Stop then Start, or a reconnect) must add to
what was said before, never wipe it: transcript lines and audio files alike."""
import asyncio
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.batch_router as batch_router
import routers.stream_router as stream_router
from services import audio_archive, live_streams


def test_open_recording_never_reuses_a_file(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    p1, f1 = audio_archive.open_recording("sess", suffix="junior")
    f1.write(b"first take")
    f1.close()
    p2, f2 = audio_archive.open_recording("sess", suffix="junior")
    f2.close()
    assert p1 != p2
    assert p1.read_bytes() == b"first take"
    assert p1.name.startswith("sess_junior_") and p1.suffix == ".pcm"


class _FakeASRSession:
    def __init__(self, lines):
        self._lines = lines
        self._done = asyncio.Event()

    async def connect(self): pass
    async def send_audio(self, data): pass
    async def pause(self): pass
    async def resume(self): pass
    async def close(self): pass

    async def finish(self):
        self._done.set()

    async def events(self):
        for text in self._lines:
            yield SimpleNamespace(type="final", original=text, translated=text,
                                  speaker="1", message=None, debug=None)
        await self._done.wait()
        yield SimpleNamespace(type="finished")


def _setup_stream(monkeypatch, sess, new_lines, tmp_path, audio=b"", take=None):
    provider = SimpleNamespace(
        name="fake",
        capabilities=SimpleNamespace(supports_native_translation=True),
        create_session=lambda cfg: _FakeASRSession(new_lines),
    )

    class _DB:
        def commit(self): pass
        def refresh(self, o): pass
        def close(self): pass

    monkeypatch.setattr(stream_router, "get_realtime_asr", lambda name=None: provider)
    monkeypatch.setattr(stream_router, "get_db", lambda: iter([_DB()]))
    monkeypatch.setattr(stream_router, "get_session", lambda db, sid: sess)
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)

    async def fake_finalize(path):     # no ffmpeg in tests: keep the raw file
        return path if path.stat().st_size else None
    monkeypatch.setattr(stream_router.audio_archive, "finalize", fake_finalize)

    saved, finished = [], []
    monkeypatch.setattr(stream_router, "_save_lines", lambda sid, snap, role: saved.append(snap))
    monkeypatch.setattr(stream_router, "_finish_recording",
                        lambda sid, role, stored, has, rec=None: finished.append((stored, has)))
    # No database here: takes are tested in test_recordings_db.
    monkeypatch.setattr(stream_router.recording_service, "start_or_resume",
                        lambda db, sess, role, key, n: (SimpleNamespace(id=None, take_no=1), n))
    params = {"type": "junior_doctor"}
    if take is not None:
        params["take"] = take

    class _WS:
        query_params = params

        def __init__(self):
            self.sent = []
            self._audio_sent = False

        async def accept(self): pass
        async def close(self, code=1000, reason=None): pass

        async def send_json(self, data):
            self.sent.append(data)

        async def receive(self):
            if audio and not self._audio_sent:
                self._audio_sent = True
                return {"type": "websocket.receive", "bytes": audio}
            while sum(1 for m in self.sent if m.get("type") == "transcript") < len(new_lines):
                await asyncio.sleep(0.005)
            return {"type": "websocket.disconnect"}

    return _WS(), saved, finished


def _run_stream(monkeypatch, sess, new_lines, tmp_path, audio=b"", take=None):
    ws, saved, finished = _setup_stream(monkeypatch, sess, new_lines, tmp_path, audio, take)
    asyncio.run(stream_router.audio_stream(ws, "s1"))
    return ws, saved, finished


def test_second_recording_continues_the_saved_transcript(tmp_path, monkeypatch):
    earlier = [{"original": "take one a", "translated": "take one a"},
               {"original": "take one b", "translated": "take one b"}]
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=earlier, nurse_transcript=None, transcript=None)

    ws, saved, finished = _run_stream(monkeypatch, sess, ["take two a"], tmp_path)

    history = [m for m in ws.sent if m.get("type") == "history"]
    assert history and history[0]["base"] == 2
    assert [l["original"] for l in history[0]["lines"]] == ["take one a", "take one b"]
    assert [l["original"] for l in saved[-1]] == ["take one a", "take one b", "take two a"]


def test_audio_kept_even_without_transcript(tmp_path, monkeypatch):
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=None, nurse_transcript=None, transcript=None)
    ws, saved, finished = _run_stream(monkeypatch, sess, [], tmp_path, audio=b"\x01\x00" * 800)
    files = list(tmp_path.rglob("s1_junior_*.pcm"))
    assert len(files) == 1 and files[0].stat().st_size == 1600
    assert saved == []             # nothing said: the saved transcript is left alone
    assert finished == [(files[0], False)]   # but the audio path is still recorded


class _DummyDB:
    def commit(self): pass
    def refresh(self, o): pass
    def close(self): pass


def _batch_client(monkeypatch, sess, new_lines, tmp_path):
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(batch_router, "get_db", lambda: iter([_DummyDB()]))
    monkeypatch.setattr(batch_router, "get_session", lambda db, sid: sess)
    saved = []
    monkeypatch.setattr(batch_router, "save_transcript",
                        lambda db, sid, lines, role="senior_doctor": saved.append(lines))

    async def fake_transcribe(audio_bytes, file_format="wav", department=None):
        return [dict(l) for l in new_lines]
    monkeypatch.setattr(batch_router, "transcribe_audio", fake_transcribe)
    app = FastAPI()
    app.include_router(batch_router.router)
    return TestClient(app), saved


def test_stop_retranscription_replaces_only_the_latest_take(monkeypatch, tmp_path):
    earlier = [{"original": "one", "translated": "one"}, {"original": "two", "translated": "two"},
               {"original": "live three", "translated": "live three"}]
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=earlier, nurse_transcript=None, transcript=None)
    client, saved = _batch_client(monkeypatch, sess, [{"original": "batch three", "translated": "batch three"}], tmp_path)

    res = client.post("/api/batch/transcribe",
                      data={"session_id": "s1", "type": "junior_doctor", "base_count": "2"},
                      files={"audio": ("recording.wav", b"RIFF0000", "audio/wav")})
    assert res.status_code == 200
    assert [l["original"] for l in res.json()["transcript"]] == ["one", "two", "batch three"]
    assert [l["original"] for l in saved[-1]] == ["one", "two", "batch three"]


def test_empty_retranscription_keeps_the_live_transcript(monkeypatch, tmp_path):
    earlier = [{"original": "one", "translated": "one"}]
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=earlier, nurse_transcript=None, transcript=None)
    client, saved = _batch_client(monkeypatch, sess, [], tmp_path)
    res = client.post("/api/batch/transcribe",
                      data={"session_id": "s1", "type": "junior_doctor", "base_count": "0"},
                      files={"audio": ("recording.wav", b"RIFF0000", "audio/wav")})
    assert res.status_code == 200
    assert res.json()["transcript"] == []
    assert saved == []


# --- Step 3: a dropped connection continues the same recording -------------

def _old_connection(sess, late_lines, delay=0.05):
    """A live connection for the junior role that, when stopped, takes a moment
    to save its last lines (as the real one does) before releasing."""
    live = live_streams.register("s1", "junior_doctor")

    async def old_send():
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            await asyncio.sleep(delay)
            sess.junior_transcript = list(late_lines)
            live_streams.release("s1", "junior_doctor", live)
    live.send_task = asyncio.create_task(old_send())
    return live


def test_reconnect_waits_for_the_old_connection_to_save(tmp_path, monkeypatch):
    before = [{"original": "said before the drop", "translated": "said before the drop"}]
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=[], nurse_transcript=None, transcript=None)
    ws, saved, _ = _setup_stream(monkeypatch, sess, ["after the drop"], tmp_path)

    async def scenario():
        old = _old_connection(sess, before)
        await asyncio.sleep(0)
        await stream_router.audio_stream(ws, "s1")
        assert old.lines_saved.is_set()

    asyncio.run(scenario())
    history = [m for m in ws.sent if m.get("type") == "history"][0]
    assert [l["original"] for l in history["lines"]] == ["said before the drop"]
    assert [l["original"] for l in saved[-1]] == ["said before the drop", "after the drop"]
    assert ("s1", "junior_doctor") not in live_streams._live


def test_take_id_names_the_audio_pieces(tmp_path, monkeypatch):
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=None, nurse_transcript=None, transcript=None)
    _run_stream(monkeypatch, sess, [], tmp_path, audio=b"\x01\x00" * 10, take="ab12cd34")
    _run_stream(monkeypatch, sess, [], tmp_path, audio=b"\x01\x00" * 10, take="ab12cd34")
    _run_stream(monkeypatch, sess, [], tmp_path, audio=b"\x01\x00" * 10, take="../evil")
    pieces = sorted(p.name for p in tmp_path.rglob("s1_junior_tab12cd34_*.pcm"))
    assert len(pieces) == 2 and pieces[0] != pieces[1]
    assert not list(tmp_path.rglob("*evil*"))
    assert len(list(tmp_path.rglob("s1_junior_*.pcm"))) == 3


def test_keep_upload_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    a = audio_archive.keep_upload("s1", b"first", "junior", "ab12", "webm")
    b = audio_archive.keep_upload("s1", b"second", "junior", "ab12", "webm")
    assert a != b and a.read_bytes() == b"first" and b.read_bytes() == b"second"
    assert a.name.startswith("s1_junior_tab12_full_")


def test_stop_keeps_the_uploaded_full_recording(tmp_path, monkeypatch):
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=[], nurse_transcript=None, transcript=None)
    client, _ = _batch_client(monkeypatch, sess, [], tmp_path)
    res = client.post("/api/batch/transcribe",
                      data={"session_id": "s1", "type": "junior_doctor", "take": "ab12"},
                      files={"audio": ("recording.webm", b"some audio", "audio/webm")})
    assert res.status_code == 200
    kept = list(tmp_path.rglob("s1_junior_tab12_full_*.webm"))
    assert len(kept) == 1 and kept[0].read_bytes() == b"some audio"


def test_stop_transcription_waits_for_the_live_save(monkeypatch):
    """Stop's final transcription must not be overwritten by the live
    connection's last save, which used to be able to land after it."""
    live_line = {"original": "live one", "translated": "live one"}
    sess = SimpleNamespace(id="s1", status="started", department="Neurology",
                           junior_transcript=[], nurse_transcript=None, transcript=None)
    saved = []
    monkeypatch.setattr(batch_router, "save_transcript",
                        lambda db, sid, lines, role="senior_doctor": saved.append(list(lines)))

    async def fake_transcribe(audio_bytes, file_format="wav", department=None):
        return [{"original": "batch two", "translated": "batch two"}]
    monkeypatch.setattr(batch_router, "transcribe_audio", fake_transcribe)

    async def scenario():
        old = _old_connection(sess, [live_line, {"original": "live two", "translated": "live two"}])
        await asyncio.sleep(0)
        res = await batch_router._run_and_save_batch(
            _DummyDB(), sess, "s1", b"x", "wav", "junior_doctor", "u", "JUNIOR_DOCTOR", base_count=1)
        assert old.lines_saved.is_set()
        return res

    res = asyncio.run(scenario())
    assert [l["original"] for l in res["transcript"]] == ["live one", "batch two"]
    assert [l["original"] for l in saved[-1]] == ["live one", "batch two"]
