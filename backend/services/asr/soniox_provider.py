"""Soniox adapter implementing both RealtimeASRProvider and BatchASRProvider."""

import asyncio
import logging
from typing import AsyncIterator

from soniox import AsyncSonioxClient, SonioxClient

from config import SONIOX_API_KEY
from services.asr.base import ASRCapabilities, ASREvent, ASRSessionConfig
from services.soniox_config import build_batch_config, build_realtime_config
from services.token_parser import TokenParser
from services.word_grouper import WordGrouper

logger = logging.getLogger(__name__)

UPLOAD_TIMEOUT_SEC = 120
WAIT_TIMEOUT_SEC = 180
CONNECT_TIMEOUT_SEC = 10
CONNECT_RETRIES = 3


class SonioxRealtimeSession:
    """Wraps AsyncSonioxClient realtime websocket lifecycle into normalized ASREvents."""

    def __init__(self, config: ASRSessionConfig):
        self._config = config
        self._client_cm = None
        self._client = None
        self._stt_cm = None
        self._stt = None
        self._parser = TokenParser()
        self._grouper = WordGrouper()

    async def connect(self) -> None:
        rt_cfg = build_realtime_config(department=self._config.department)
        self._client_cm = AsyncSonioxClient(api_key=SONIOX_API_KEY)
        self._client = await self._client_cm.__aenter__()

        last_error = None
        for attempt in range(1, CONNECT_RETRIES + 1):
            try:
                ctx = self._client.realtime.stt.connect(config=rt_cfg)
                stt = await asyncio.wait_for(ctx.__aenter__(), timeout=CONNECT_TIMEOUT_SEC)
                self._stt_cm = ctx
                self._stt = stt
                return
            except Exception as e:
                last_error = e
                logger.warning(f"Soniox connect attempt {attempt}/{CONNECT_RETRIES} failed: {type(e).__name__}: {e}")
                if attempt < CONNECT_RETRIES:
                    await asyncio.sleep(min(2**attempt, 4))
        raise last_error

    async def send_audio(self, pcm_bytes: bytes) -> None:
        if self._stt:
            await self._stt.send_byte_chunk(pcm_bytes)

    async def pause(self) -> None:
        if self._stt:
            await self._stt.pause()

    async def resume(self) -> None:
        if self._stt:
            await self._stt.resume()

    async def finish(self) -> None:
        if self._stt:
            await self._stt.finish()

    async def events(self) -> AsyncIterator[ASREvent]:
        try:
            async for event in self._stt.receive_events():
                if event.error_code:
                    logger.error(f"Soniox error: {event.error_code} - {event.error_message}")
                    yield ASREvent(
                        type="error",
                        message="Transcription service reported an error. Try again in a moment.",
                    )
                    break

                self._parser.start_event()
                for token in event.tokens:
                    if getattr(token, "is_final", False):
                        for word in self._grouper.feed(token):
                            yield ASREvent(type="token_debug", debug=word)

                    result = self._parser.feed(token)
                    if result:
                        yield ASREvent(
                            type="final",
                            original=result["original"],
                            translated=result["translated"],
                            speaker=result.get("speaker"),
                        )

                pending = self._parser.pending()
                yield ASREvent(
                    type="partial",
                    original=pending["original"],
                    translated=pending["translated"],
                )

                if event.finished:
                    yield ASREvent(type="finished")
                    break
        finally:
            remaining = self._parser.flush()
            if remaining:
                yield ASREvent(
                    type="final",
                    original=remaining["original"],
                    translated=remaining["translated"],
                    speaker=remaining.get("speaker"),
                )

    async def close(self) -> None:
        if self._stt_cm is not None:
            try:
                await self._stt_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._stt_cm = None
            self._stt = None
        if self._client_cm is not None:
            try:
                await self._client_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._client_cm = None
            self._client = None


class SonioxASRProvider:
    name = "soniox"
    capabilities = ASRCapabilities(
        supports_realtime=True,
        supports_batch=True,
        supports_native_translation=True,
        supports_diarization=True,
        expected_sample_rate=16000,
    )

    def create_session(self, config: ASRSessionConfig) -> SonioxRealtimeSession:
        return SonioxRealtimeSession(config)

    def _transcribe_sync(
        self,
        audio_bytes: bytes,
        file_format: str,
        batch_cfg,
    ) -> list[dict]:
        """Run batch upload & polling via sync SonioxClient in a worker thread.

        Avoids Windows anyio/httpcore async proxy WriteTimeout on multi-MB WAV uploads.
        """
        with SonioxClient(api_key=SONIOX_API_KEY, timeout_sec=UPLOAD_TIMEOUT_SEC) as client:
            logger.info("Uploading %.2f MB (%s) to Soniox batch STT...", len(audio_bytes) / 1e6, file_format)
            uploaded = client.files.upload(
                audio_bytes,
                filename=f"recording.{file_format}",
            )
            logger.info("Uploaded to Soniox (file_id=%s); starting transcription...", uploaded.id)

            try:
                transcription = client.stt.create(
                    model="stt-async-v6",
                    file_id=uploaded.id,
                    config=batch_cfg,
                )
                logger.info("Soniox job created (id=%s); waiting for completion...", transcription.id)
                transcription = client.stt.wait(
                    transcription.id,
                    interval_sec=1.5,
                    timeout_sec=WAIT_TIMEOUT_SEC,
                )

                if transcription.status != "completed":
                    logger.error(f"Transcription failed: {transcription.error_message}")
                    client.stt.delete_if_exists(transcription.id)
                    raise RuntimeError(transcription.error_message)

                try:
                    result = client.stt.get_transcript(transcription.id)
                    lines = _parse_batch_tokens(result.tokens)
                    logger.info(f"Transcription complete: {len(result.text)} chars, {len(lines)} lines")
                    return lines
                finally:
                    client.stt.delete_if_exists(transcription.id)
            finally:
                client.files.delete_if_exists(uploaded.id)

    async def transcribe(
        self,
        audio_bytes: bytes,
        file_format: str = "wav",
        config: ASRSessionConfig | None = None,
    ) -> list[dict]:
        dept = config.department if config else None
        batch_cfg = build_batch_config(department=dept)
        try:
            return await asyncio.to_thread(
                self._transcribe_sync, audio_bytes, file_format, batch_cfg
            )
        except RuntimeError:
            raise
        except Exception as e:
            logger.error("Soniox batch STT failed: %s: %s", type(e).__name__, e)
            raise RuntimeError(f"{type(e).__name__}: {e}") from e


def _parse_batch_tokens(tokens) -> list[dict]:
    """Segment Soniox batch tokens into speaker/translation-aligned lines.

    Batch transcripts have no <end> endpoint tokens, so we flush when a translated
    segment finishes before the next spoken segment starts, or when the speaker changes.
    """
    parser = TokenParser()
    lines: list[dict] = []
    saw_translation = False
    last_speaker: str | None = None

    for token in tokens:
        status = getattr(token, "translation_status", None)
        spk = getattr(token, "speaker", None)

        if status == "translation":
            saw_translation = True
        elif getattr(token, "text", None) != "<end>":
            speaker_changed = (
                spk is not None
                and last_speaker is not None
                and str(spk) != last_speaker
                and bool(parser.original_tokens)
            )
            if saw_translation or speaker_changed:
                flushed = parser.flush()
                if flushed:
                    lines.append(flushed)
                saw_translation = False
            if spk is not None:
                last_speaker = str(spk)

        line = parser.feed(token)
        if line:
            lines.append(line)
            saw_translation = False

    remaining = parser.flush()
    if remaining:
        lines.append(remaining)
    return lines
