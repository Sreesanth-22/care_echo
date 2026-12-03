"""Batch speech-to-text service — delegates to the configured BatchASRProvider."""

import logging
from services.asr import ASRSessionConfig, get_batch_asr
from services import llm_service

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

    if not provider.capabilities.supports_native_translation:
        for line in lines:
            orig = (line.get("original") or "").strip()
            trans = (line.get("translated") or "").strip()
            if orig and (not trans or trans == orig):
                line["translated"] = await llm_service.translate_to_english(orig)

    return lines
