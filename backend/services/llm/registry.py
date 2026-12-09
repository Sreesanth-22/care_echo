"""Plug-and-play LLM provider registry."""

from dataclasses import asdict
from typing import Callable

from config import LLM_PROVIDER
from services.llm.base import LLMProvider
from services.llm.groq_provider import GroqLLMProvider
from services.llm.openai_compat_provider import OpenAICompatLLMProvider

_LLM_REGISTRY: dict[str, Callable[[], LLMProvider]] = {}


def register_llm_provider(name: str, factory: Callable[[], LLMProvider]) -> None:
    _LLM_REGISTRY[name.strip().lower()] = factory


def get_llm_provider(name: str | None = None) -> LLMProvider:
    key = (name or LLM_PROVIDER or "groq").strip().lower()
    factory = _LLM_REGISTRY.get(key)
    if not factory:
        raise ValueError(f"Unknown LLM provider: {key!r}. Available: {sorted(_LLM_REGISTRY)}")
    return factory()


def list_llm_providers() -> list[dict]:
    out = []
    for name in sorted(_LLM_REGISTRY):
        provider = _LLM_REGISTRY[name]()
        out.append({
            "name": name,
            "capabilities": asdict(provider.capabilities),
        })
    return out


# Built-in default provider
register_llm_provider("groq", GroqLLMProvider)


def _medgemma() -> LLMProvider:
    import config
    return OpenAICompatLLMProvider(
        name="medgemma",
        base_url=config.MEDGEMMA_BASE_URL,
        model=config.MEDGEMMA_MODEL,
        api_key=config.MEDGEMMA_API_KEY,
        json_mode=config.MEDGEMMA_JSON_MODE,
        timeout_sec=config.MEDGEMMA_TIMEOUT_SEC,
    )


register_llm_provider("medgemma", _medgemma)
