"""Batch speech-to-text service — delegates to the configured BatchASRProvider."""

import logging
from services.asr import ASRSessionConfig, get_batch_asr
from services import llm_service
from services.transcript_service import mark_translation, needs_translation

logger = logging.getLogger(__name__)


async def transcribe_audio(
    audio_bytes: bytes,
    file_format: str = "wav",
    department: str = None,
    provider_name: str | None = None,
) -> list[dict]:
    provider = get_batch_asr(provider_name)
    cfg = ASRSessionConfig(department=department)
    lines = await provider.transcribe(audio_bytes, file_format=file_format, config=cfg)

    # Fill in, or flag, every line that came back without English. Done for any
    # provider: one with native translation still drops a line now and then.
    native = provider.capabilities.supports_native_translation
    for line in lines:
        orig = (line.get("original") or "").strip()
        trans = (line.get("translated") or "").strip()
        if needs_translation(orig, trans) or (not native and orig and not trans):
            line["translated"], _ok = await llm_service.translate_to_english_checked(orig)
        mark_translation(line)

    return lines
