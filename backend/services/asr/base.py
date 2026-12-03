"""Provider-agnostic ASR interfaces for real-time and batch speech recognition."""

from dataclasses import dataclass, field
from typing import AsyncIterator, Literal, Protocol, runtime_checkable


@dataclass(frozen=True)
class ASRCapabilities:
    supports_realtime: bool = False
    supports_batch: bool = False
    supports_native_translation: bool = False
    supports_diarization: bool = False
    expected_sample_rate: int = 16000


@dataclass
class ASRSessionConfig:
    department: str | None = None
    language_hints: list[str] | None = None
    extra: dict = field(default_factory=dict)


@dataclass
class ASREvent:
    type: Literal["partial", "final", "error", "finished", "token_debug"]
    original: str = ""
    translated: str = ""
    speaker: str | None = None
    message: str | None = None
    debug: dict | None = None


@runtime_checkable
class RealtimeASRSession(Protocol):
    async def connect(self) -> None: ...
    async def send_audio(self, pcm_bytes: bytes) -> None: ...
    async def pause(self) -> None: ...
    async def resume(self) -> None: ...
    async def finish(self) -> None: ...
    async def close(self) -> None: ...
    def events(self) -> AsyncIterator[ASREvent]: ...


@runtime_checkable
class RealtimeASRProvider(Protocol):
    name: str
    capabilities: ASRCapabilities

    def create_session(self, config: ASRSessionConfig) -> RealtimeASRSession: ...


@runtime_checkable
class BatchASRProvider(Protocol):
    name: str
    capabilities: ASRCapabilities

    async def transcribe(
        self,
        audio_bytes: bytes,
        file_format: str = "wav",
        config: ASRSessionConfig | None = None,
    ) -> list[dict]: ...
