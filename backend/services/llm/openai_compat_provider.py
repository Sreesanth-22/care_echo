"""LLM provider for any OpenAI-compatible /chat/completions server.

Used for MedGemma served locally by LiteRT-LM (or Ollama, LM Studio, vLLM).
Local servers differ in what they accept, so JSON mode is optional and the
reply is cleaned of "thinking" text before the caller parses it.
"""

import logging
import re

import httpx

from services.llm.base import LLMCapabilities

logger = logging.getLogger(__name__)

# Gemma-family thought blocks and generic <think> blocks. The draft parser
# takes the outermost {...}, so a brace inside a thought would break it.
_THOUGHT_RE = re.compile(
    r"<unused94>.*?<unused95>|<think>.*?</think>|<thinking>.*?</thinking>",
    re.DOTALL | re.IGNORECASE,
)
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def clean_reply(text: str) -> str:
    text = _THOUGHT_RE.sub("", text or "")
    return _FENCE_RE.sub("", text).strip()


class OpenAICompatLLMProvider:
    def __init__(self, name: str, base_url: str, model: str, api_key: str = "",
                 json_mode: bool = False, timeout_sec: float = 300.0, is_local: bool = True):
        self.name = name
        self.capabilities = LLMCapabilities(supports_json_mode=json_mode, is_local=is_local)
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._api_key = api_key
        self._json_mode = json_mode
        self._timeout = timeout_sec

    async def generate(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = True,
        temperature: float = 0.1,
        max_tokens: int = 1000,
    ) -> str:
        payload = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode and self._json_mode:
            payload["response_format"] = {"type": "json_object"}
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        logger.info(f"LLM ({self.name}/{self._model}) - ({len(system)} system + {len(user)} user chars) call")
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                resp = await client.post(self._url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            text = (choice.get("message") or {}).get("content") or ""
        except Exception as e:
            logger.error(f"{self.name} call failed: {type(e).__name__}: {e}")
            raise RuntimeError("Note generation failed") from e

        if choice.get("finish_reason") == "length":
            logger.error(f"{self.name} output hit max_tokens — JSON will be truncated and unparseable")
        return clean_reply(text)
