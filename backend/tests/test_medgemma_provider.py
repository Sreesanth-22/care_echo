"""The local MedGemma provider: OpenAI-style request, thinking text stripped,
failures raised as RuntimeError so the draft keeps its previous version."""
import asyncio
import json

import httpx
import pytest

from services.llm import get_llm_provider
from services.llm import openai_compat_provider as ocp


def _patch_transport(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(ocp.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_request_and_cleaned_reply(monkeypatch):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        content = '<unused94>thought: {not json}<unused95>```json\n{"field_values": {}}\n```'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})

    _patch_transport(monkeypatch, handler)
    provider = get_llm_provider("medgemma")
    out = asyncio.run(provider.generate("sys", "user", max_tokens=50))
    assert json.loads(out) == {"field_values": {}}
    assert seen["url"].endswith("/v1/chat/completions")
    assert seen["body"]["messages"][0] == {"role": "system", "content": "sys"}
    assert "response_format" not in seen["body"]   # JSON mode is off unless MEDGEMMA_JSON_MODE=true


def test_server_down_raises_runtime_error(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refused")

    _patch_transport(monkeypatch, handler)
    with pytest.raises(RuntimeError):
        asyncio.run(get_llm_provider("medgemma").generate("s", "u"))
