"""Keeps the consultation audio on disk.

Written as it streams, not uploaded at the end: if the browser crashes or the
doctor closes the tab, everything up to that moment is still on disk. An
upload-on-stop design loses the whole consultation in exactly the case you most
want the recording.

The socket carries raw PCM (16 kHz, mono, s16le) because that is what Soniox is
configured for -- about 1.9 MB per minute, which is why it is transcoded to Opus
once the session ends: ~10x smaller, and a .pcm file has no header, so nothing
can play it.

Layout is date first, session last:

    <AUDIO_DIR>/2026/08/31/<session_id>.opus

so that deleting old audio is "remove one day's folder" rather than stat-ing
every file, and no single directory grows to a size Windows struggles to list.
"""

import asyncio
import logging
import subprocess
import shutil
from datetime import date, timedelta
from pathlib import Path
from fastapi import Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from config import AUDIO_DIR, AUDIO_RETENTION_DAYS, FFMPEG_BIN

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
CHANNELS = 1
OPUS_BITRATE = "24k"        # speech at 16 kHz; ~8 MB for a 45 minute consult


def _day_dir(when: date = None) -> Path:
    return AUDIO_DIR / f"{when or date.today():%Y/%m/%d}"


def open_recording(session_id: str, suffix: str = "") -> tuple[Path, object]:
    """Create the raw file and hand back an open handle to append chunks to."""
    filename = f"{session_id}_{suffix}.pcm" if suffix else f"{session_id}.pcm"
    path = _day_dir() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    return path, open(path, "wb")


def save_batch_audio(session_id: str, audio_bytes: bytes, ext: str = "wav") -> Path:
    """Save consultation audio received via batch upload (e.g. 16kHz WAV)."""
    dir_path = _day_dir()
    dir_path.mkdir(parents=True, exist_ok=True)
    out_path = dir_path / f"{session_id}.{ext}"
    with open(out_path, "wb") as f:
        f.write(audio_bytes)
    logger.info("Batch audio archived: %s (%.2f MB)", out_path.name, len(audio_bytes) / 1e6)
    return out_path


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


def purge_expired(days: int = None) -> list[Path]:
    """Delete day folders past the retention window. Returns what was removed.

    Deliberately a plain function with no scheduling of its own: it belongs in a
    task that can be monitored, not inside the API process where a silent
    failure looks like nothing happening.
    """
    cutoff = date.today() - timedelta(days=days if days is not None else AUDIO_RETENTION_DAYS)
    removed = []
    for day_dir in sorted(AUDIO_DIR.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]")):
        year, month, day = day_dir.parts[-3:]
        try:
            when = date(int(year), int(month), int(day))
        except ValueError:
            continue
        if when < cutoff:
            shutil.rmtree(day_dir, ignore_errors=True)
            removed.append(day_dir)
    return removed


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
