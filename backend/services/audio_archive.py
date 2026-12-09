"""Keeps the consultation audio on disk.

Written as it streams, not uploaded at the end: if the browser crashes or the
doctor closes the tab, everything up to that moment is still on disk. An
upload-on-stop design loses the whole consultation in exactly the case you most
want the recording.

The socket carries raw PCM (16 kHz, mono, s16le) because that is what Soniox is
configured for -- about 1.9 MB per minute, which is why it is transcoded to Opus
once the session ends: ~10x smaller, and a .pcm file has no header, so nothing
can play it.

Layout is date first, then one file per recording:

    <AUDIO_DIR>/2026/08/31/<session_id>_<role>_t<take>_<HHMMSS>_<tag>.opus
    <AUDIO_DIR>/2026/08/31/<session_id>_<role>_t<take>_full_<HHMMSS>_<tag>.opus

`take` is the browser's id for one recording (Start to Stop). A network drop
splits a recording into several live pieces with the same take id; the "full"
file is the browser's own copy of the whole recording, uploaded at Stop.

so no single directory grows to a size Windows struggles to list.

Audio is never deleted by the app: every recording is kept, as the hospital's
dataset. There is no retention window (it was removed on 8 Dec 2026). Back up
AUDIO_DIR together with the database.
"""

import asyncio
import logging
import subprocess
import uuid
from datetime import date, datetime
from pathlib import Path
from fastapi import Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from config import AUDIO_DIR, FFMPEG_BIN

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
CHANNELS = 1
OPUS_BITRATE = "24k"        # speech at 16 kHz; ~8 MB for a 45 minute consult


def _day_dir(when: date = None) -> Path:
    return AUDIO_DIR / f"{when or date.today():%Y/%m/%d}"


def _stem(session_id: str, suffix: str = "", take: str = "") -> str:
    stem = f"{session_id}_{suffix}" if suffix else f"{session_id}"
    return f"{stem}_t{take}" if take else stem


def open_recording(session_id: str, suffix: str = "", take: str = "") -> tuple[Path, object]:
    """Create a new raw file and hand back an open handle to append chunks to.

    Every connection gets its own file (time + a random tag in the name), opened
    with "xb" so an existing recording can never be overwritten: a second Start
    for the same role, or a reconnect mid-recording, used to reopen
    <session>_<role>.pcm and wipe what was recorded before.
    """
    stamp = f"{datetime.now():%H%M%S}_{uuid.uuid4().hex[:6]}"
    path = _day_dir() / f"{_stem(session_id, suffix, take)}_{stamp}.pcm"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, open(path, "xb")


def save_batch_audio(session_id: str, audio_bytes: bytes, ext: str = "wav") -> Path:
    """Save consultation audio received via batch upload (e.g. 16kHz WAV)."""
    dir_path = _day_dir()
    dir_path.mkdir(parents=True, exist_ok=True)
    out_path = dir_path / f"{session_id}.{ext}"
    with open(out_path, "wb") as f:
        f.write(audio_bytes)
    logger.info("Batch audio archived: %s (%.2f MB)", out_path.name, len(audio_bytes) / 1e6)
    return out_path


def keep_upload(session_id: str, audio_bytes: bytes, suffix: str = "",
                take: str = "", ext: str = "wav") -> Path:
    """Keep the browser's copy of a whole recording, sent at Stop.

    The live pieces miss whatever was said while the connection was down for
    longer than the browser could hold it; this copy has all of it. Written to
    a new file (never overwriting), then turned into Opus when ffmpeg can.
    Blocking: call it in a worker thread.
    """
    ext = (ext or "wav").lower()
    if not ext.isalnum():
        ext = "bin"
    stamp = f"{datetime.now():%H%M%S}_{uuid.uuid4().hex[:6]}"
    path = _day_dir() / f"{_stem(session_id, suffix, take)}_full_{stamp}.{ext}"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as f:
        f.write(audio_bytes)
    if ext != "wav":
        return path
    opus_path = path.with_suffix(".opus")
    command = [FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-n",
               "-i", str(path), "-c:a", "libopus", "-b:a", OPUS_BITRATE, str(opus_path)]
    try:
        process = subprocess.run(command, capture_output=True, check=False)
    except FileNotFoundError:
        logger.error("ffmpeg not found (%s) - keeping WAV at %s", FFMPEG_BIN, path)
        return path
    if process.returncode != 0:
        logger.error("ffmpeg failed on upload (%s): %s", process.returncode,
                     process.stderr.decode(errors="replace")[:400])
        return path
    path.unlink(missing_ok=True)
    logger.info("Full recording kept: %s", opus_path.name)
    return opus_path


async def finalize(pcm_path: Path) -> Path | None:
    """Transcode to Opus and drop the raw file. Returns the kept path, or None.

    The .pcm is only deleted once ffmpeg reports success -- a failed transcode
    must leave the recording behind, not destroy it. If ffmpeg is missing
    entirely the raw file is kept as-is rather than lost.
    """
    if not pcm_path.exists() or pcm_path.stat().st_size == 0:
        pcm_path.unlink(missing_ok=True)
        return None

    opus_path = pcm_path.with_suffix(".opus")
    command = [
        FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "s16le", "-ar", str(SAMPLE_RATE), "-ac", str(CHANNELS),
        "-i", str(pcm_path),
        "-c:a", "libopus", "-b:a", OPUS_BITRATE,
        str(opus_path),
    ]

    # Run in a worker thread rather than asyncio.create_subprocess_exec:
    # uvicorn uses the SelectorEventLoop on Windows, which has no subprocess
    # support and raises NotImplementedError. to_thread works on every platform
    # and still keeps the blocking wait off the event loop.
    try:
        process = await asyncio.to_thread(
            subprocess.run, command, capture_output=True, check=False
        )
    except FileNotFoundError:
        logger.error("ffmpeg not found (%s) - keeping raw PCM at %s", FFMPEG_BIN, pcm_path)
        return pcm_path

    if process.returncode != 0:
        logger.error("ffmpeg failed (%s): %s", process.returncode,
                     process.stderr.decode(errors="replace")[:400])
        return pcm_path

    raw_mb = pcm_path.stat().st_size / 1e6
    opus_mb = opus_path.stat().st_size / 1e6
    pcm_path.unlink(missing_ok=True)
    logger.info("Audio archived: %s (%.1f MB -> %.1f MB)", opus_path.name, raw_mb, opus_mb)
    return opus_path


def is_inside_archive(path: Path) -> bool:
    """Guard for anything serving a stored path back out.

    A path read from the database is still input. The day something can
    influence it, this is what separates serving a recording from serving .env.
    """
    try:
        return AUDIO_DIR.resolve() in path.resolve().parents
    except OSError:
        return False


def _parse_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse an HTTP Range header ('bytes=start-end'). Returns None if invalid or unsatisfiable."""
    if not range_header or not range_header.strip().lower().startswith("bytes="):
        return None
    spec = range_header.strip()[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_str, end_str = spec.split("-", 1)
    try:
        if not start_str and end_str:
            suffix_len = int(end_str)
            if suffix_len <= 0 or file_size == 0:
                return None
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        elif start_str and not end_str:
            start = int(start_str)
            end = file_size - 1
        elif start_str and end_str:
            start = int(start_str)
            end = min(int(end_str), file_size - 1)
        else:
            return None
    except ValueError:
        return None

    if start < 0 or start > end or start >= file_size:
        return None
    return start, end


def range_file_response(
    path: Path,
    request: Request,
    media_type: str,
    filename: str | None = None,
) -> Response:
    """Serve an audio file with HTTP Range (206 Partial Content) support for browser seeking."""
    file_size = path.stat().st_size
    range_header = request.headers.get("range")
    disposition = f'inline; filename="{filename or path.name}"'

    if not range_header:
        return FileResponse(
            path,
            media_type=media_type,
            filename=filename or path.name,
            content_disposition_type="inline",
            headers={"Accept-Ranges": "bytes"},
        )

    byte_range = _parse_byte_range(range_header, file_size)
    if byte_range is None:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    start, end = byte_range
    content_length = end - start + 1

    def iter_file():
        chunk_size = 64 * 1024
        with open(path, "rb") as f:
            f.seek(start)
            remaining = content_length
            while remaining > 0:
                chunk = f.read(min(chunk_size, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(
        iter_file(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Disposition": disposition,
        },
    )
