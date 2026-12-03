import asyncio
import json
import pytest

from services import batch_stt_service, llm_service
from services.asr import (
    ASRCapabilities,
    ASREvent,
    ASRSessionConfig,
    get_batch_asr,
    get_realtime_asr,
    list_asr_providers,
    register_batch_asr,
    register_realtime_asr,
)
from services.llm import (
    LLMCapabilities,
    get_llm_provider,
    list_llm_providers,
    register_llm_provider,
)


def test_default_providers_are_registered():
    asr_names = {p["name"] for p in list_asr_providers()}
    llm_names = {p["name"] for p in list_llm_providers()}
    assert "soniox" in asr_names
    assert "groq" in llm_names
    assert get_realtime_asr("soniox").capabilities.supports_realtime is True
    assert get_batch_asr("soniox").capabilities.supports_native_translation is True
    assert get_llm_provider("groq").capabilities.supports_json_mode is True


def test_unknown_provider_raises_value_error():
    with pytest.raises(ValueError):
        get_batch_asr("nonexistent_asr")
    with pytest.raises(ValueError):
        get_realtime_asr("nonexistent_asr")
    with pytest.raises(ValueError):
        get_llm_provider("nonexistent_llm")


def test_custom_llm_and_verbatim_batch_asr_plug_and_play(monkeypatch):
    class MockLocalLLM:
        name = "mock_local_llm"
        capabilities = LLMCapabilities(supports_json_mode=True, is_local=True)

        async def generate(self, system, user, *, json_mode=True, temperature=0.1, max_tokens=1000):
            return json.dumps({"english_translation": f"EN({user})"})

    class MockLocalBatchASR:
        name = "mock_whisper_local"
        capabilities = ASRCapabilities(
            supports_realtime=False,
            supports_batch=True,
            supports_native_translation=False,
            supports_diarization=True,
        )

        async def transcribe(self, audio_bytes, file_format="wav", config=None):
            return [{"original": "நெஞ்சு வலி", "translated": "", "speaker": "1"}]

    register_llm_provider("mock_local_llm", MockLocalLLM)
    register_batch_asr("mock_whisper_local", MockLocalBatchASR)
    monkeypatch.setattr("services.llm.registry.LLM_PROVIDER", "mock_local_llm")

    # 1. LLM delegates to the registered local LLM provider
    raw = asyncio.run(llm_service.generate("sys", "hello", provider_name="mock_local_llm"))
    assert json.loads(raw)["english_translation"] == "EN(hello)"

    # 2. Batch ASR without native translation automatically falls back to active LLM provider
    lines = asyncio.run(
        batch_stt_service.transcribe_audio(b"wav", provider_name="mock_whisper_local")
    )
    assert lines == [{"original": "நெஞ்சு வலி", "translated": "EN(நெஞ்சு வலி)", "speaker": "1"}]


def test_custom_realtime_asr_provider_plug_and_play():
    class MockRealtimeSession:
        def __init__(self, config):
            self.config = config
            self.connected = False

        async def connect(self):
            self.connected = True

        async def send_audio(self, pcm_bytes):
            pass

        async def pause(self):
            pass

        async def resume(self):
            pass

        async def finish(self):
            pass

        async def close(self):
            self.connected = False

        async def events(self):
            yield ASREvent(type="final", original="Hi", translated="Hi", speaker="1")
            yield ASREvent(type="finished")

    class MockRealtimeProvider:
        name = "mock_rt"
        capabilities = ASRCapabilities(supports_realtime=True, supports_native_translation=True)

        def create_session(self, config: ASRSessionConfig):
            return MockRealtimeSession(config)

    register_realtime_asr("mock_rt", MockRealtimeProvider)
    provider = get_realtime_asr("mock_rt")
    sess = provider.create_session(ASRSessionConfig(department="Cardiology"))

    async def _run():
        await sess.connect()
        assert sess.connected is True
        evts = [e async for e in sess.events()]
        await sess.close()
        return evts

    evts = asyncio.run(_run())
    assert [e.type for e in evts] == ["final", "finished"]
    assert evts[0].original == "Hi"
