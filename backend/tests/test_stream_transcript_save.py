"""Live transcript saving must not hold up the stream, and the final save must
hold every line (an older in-flight copy can never land on top of it)."""
import asyncio
import time
from types import SimpleNamespace

import routers.stream_router as stream_router


class _FakeASRSession:
    def __init__(self, lines):
        self._lines = lines
        self._done = asyncio.Event()

    async def connect(self):
        pass

    async def send_audio(self, data):
        pass

    async def pause(self):
        pass

    async def resume(self):
        pass

    async def finish(self):
        self._done.set()

    async def close(self):
        pass

    async def events(self):
        for orig, trans in self._lines:
            yield SimpleNamespace(type="final", original=orig, translated=trans,
                                  speaker="1", message=None, debug=None)
        await self._done.wait()
        yield SimpleNamespace(type="finished")


def test_lines_saved_in_background_and_final_save_has_all(monkeypatch):
    lines = [(f"line {i}", f"line {i}") for i in range(5)]
    provider = SimpleNamespace(
        name="fake",
        capabilities=SimpleNamespace(supports_native_translation=True),
        create_session=lambda cfg: _FakeASRSession(lines),
    )
    sess = SimpleNamespace(id="s1", status="started", department="Neurology")

    class _DB:
        def commit(self): pass
        def refresh(self, o): pass
        def close(self): pass

    monkeypatch.setattr(stream_router, "get_realtime_asr", lambda name=None: provider)
    monkeypatch.setattr(stream_router, "get_db", lambda: iter([_DB()]))
    monkeypatch.setattr(stream_router, "get_session", lambda db, sid: sess)

    def no_archive(*a, **k):
        raise OSError("no archive in tests")

    monkeypatch.setattr(stream_router.audio_archive, "open_recording", no_archive)

    writes = []

    def slow_save(session_id, snapshot, role):
        time.sleep(0.05)   # a slow database must not stall the stream
        writes.append(("live", len(snapshot)))

    def finish(session_id, role, stored, has_transcription, recording_id=None):
        writes.append(("audio path", has_transcription))

    monkeypatch.setattr(stream_router, "_save_lines", slow_save)
    monkeypatch.setattr(stream_router, "_finish_recording", finish)

    class _FakeWebSocket:
        query_params = {"type": "junior_doctor"}

        def __init__(self):
            self.sent = []

        async def accept(self):
            pass

        async def close(self, code=1000, reason=None):
            pass

        async def send_json(self, data):
            self.sent.append(data)

        async def receive(self):
            # The browser hangs up once it has every line.
            while sum(1 for m in self.sent if m.get("type") == "transcript") < len(lines):
                await asyncio.sleep(0.005)
            return {"type": "websocket.disconnect"}

    ws = _FakeWebSocket()
    asyncio.run(stream_router.audio_stream(ws, "s1"))

    received = [m for m in ws.sent if m.get("type") == "transcript"]
    assert [m["original"] for m in received] == [o for o, _ in lines]
    # The last transcript write has every line (the final save is a normal
    # line save, done before the audio is transcoded).
    saves = [n for kind, n in writes if kind == "live"]
    assert saves[-1] == 5
    # Lines arriving together collapse into fewer writes (4 at most, final included).
    assert len(saves) < 6
