from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from services import audio_archive


def test_save_batch_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(audio_archive, "AUDIO_DIR", tmp_path)
    session_id = "test-session-123"
    fake_wav = b"RIFF" + b"\x00" * 40

    out_path = audio_archive.save_batch_audio(session_id, fake_wav, ext="wav")
    assert out_path.exists()
    assert out_path.name == "test-session-123.wav"
    assert out_path.read_bytes() == fake_wav
    assert audio_archive.is_inside_archive(out_path)


def test_range_file_response_supports_seeking(tmp_path):
    audio_file = tmp_path / "sample.wav"
    payload = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    audio_file.write_bytes(payload)

    mini_app = FastAPI()

    @mini_app.get("/audio")
    def _serve(request: Request):
        return audio_archive.range_file_response(audio_file, request, "audio/wav", filename="sample.wav")

    client = TestClient(mini_app)

    # Full request advertises Accept-Ranges
    r_full = client.get("/audio")
    assert r_full.status_code == 200
    assert r_full.headers.get("accept-ranges") == "bytes"
    assert r_full.content == payload

    # Explicit byte range
    r_part = client.get("/audio", headers={"Range": "bytes=0-9"})
    assert r_part.status_code == 206
    assert r_part.headers.get("accept-ranges") == "bytes"
    assert r_part.headers.get("content-range") == f"bytes 0-9/{len(payload)}"
    assert r_part.headers.get("content-length") == "10"
    assert r_part.content == payload[:10]

    # Open-ended range (seeking forward)
    r_open = client.get("/audio", headers={"Range": "bytes=10-"})
    assert r_open.status_code == 206
    assert r_open.headers.get("content-range") == f"bytes 10-{len(payload) - 1}/{len(payload)}"
    assert r_open.content == payload[10:]

    # Suffix range
    r_suffix = client.get("/audio", headers={"Range": "bytes=-5"})
    assert r_suffix.status_code == 206
    assert r_suffix.content == payload[-5:]

    # Out-of-bounds range
    r_oob = client.get("/audio", headers={"Range": "bytes=9999-"})
    assert r_oob.status_code == 416
    assert r_oob.headers.get("content-range") == f"bytes */{len(payload)}"
