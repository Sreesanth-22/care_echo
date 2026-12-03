"""Provider-agnostic LLM interface for cloud APIs and local inference servers."""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class LLMCapabilities:
    supports_json_mode: bool = True
    is_local: bool = False


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    capabilities: LLMCapabilities

    async def generate(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = True,
        temperature: float = 0.1,
        max_tokens: int = 1000,
    ) -> str: ...
