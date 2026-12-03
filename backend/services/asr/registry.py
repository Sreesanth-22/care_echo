"""Plug-and-play ASR provider registry for real-time and batch models."""

from dataclasses import asdict
from typing import Callable

from config import ASR_BATCH_PROVIDER, ASR_REALTIME_PROVIDER
from services.asr.base import BatchASRProvider, RealtimeASRProvider
from services.asr.soniox_provider import SonioxASRProvider

_REALTIME_REGISTRY: dict[str, Callable[[], RealtimeASRProvider]] = {}
_BATCH_REGISTRY: dict[str, Callable[[], BatchASRProvider]] = {}


def register_realtime_asr(name: str, factory: Callable[[], RealtimeASRProvider]) -> None:
    _REALTIME_REGISTRY[name.strip().lower()] = factory


def register_batch_asr(name: str, factory: Callable[[], BatchASRProvider]) -> None:
    _BATCH_REGISTRY[name.strip().lower()] = factory


def get_realtime_asr(name: str | None = None) -> RealtimeASRProvider:
    key = (name or ASR_REALTIME_PROVIDER or "soniox").strip().lower()
    factory = _REALTIME_REGISTRY.get(key)
    if not factory:
        raise ValueError(f"Unknown realtime ASR provider: {key!r}. Available: {sorted(_REALTIME_REGISTRY)}")
    return factory()


def get_batch_asr(name: str | None = None) -> BatchASRProvider:
    key = (name or ASR_BATCH_PROVIDER or "soniox").strip().lower()
    factory = _BATCH_REGISTRY.get(key)
    if not factory:
        raise ValueError(f"Unknown batch ASR provider: {key!r}. Available: {sorted(_BATCH_REGISTRY)}")
    return factory()


def list_asr_providers() -> list[dict]:
    names = sorted(set(_REALTIME_REGISTRY) | set(_BATCH_REGISTRY))
    out = []
    for name in names:
        provider = (_REALTIME_REGISTRY.get(name) or _BATCH_REGISTRY.get(name))()
        out.append({
            "name": name,
            "capabilities": asdict(provider.capabilities),
        })
    return out


# Built-in default provider
register_realtime_asr("soniox", SonioxASRProvider)
register_batch_asr("soniox", SonioxASRProvider)
