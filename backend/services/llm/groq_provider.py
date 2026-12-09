"""Groq LLM provider adapter."""

import logging
from groq import AsyncGroq
from config import GROQ_API_KEY, GROQ_MODEL
from services.llm.base import LLMCapabilities

logger = logging.getLogger(__name__)
MAX_OUTPUT_TOKENS = 900


class GroqLLMProvider:
    name = "groq"
    capabilities = LLMCapabilities(supports_json_mode=True, is_local=False)

    def __init__(self, api_key: str | None = None, model: str | None = None):
        self._client = AsyncGroq(api_key=api_key or GROQ_API_KEY)
        self._model = model or GROQ_MODEL

    async def generate(
        self,
        system: str,
        user: str,
        *,
        json_mode: bool = True,
        temperature: float = 0.1,
        max_tokens: int = MAX_OUTPUT_TOKENS,
    ) -> str:
        capped_tokens = min(max_tokens, MAX_OUTPUT_TOKENS)
        logger.info(f"LLM ({self._model}) - ({len(system)} system + {len(user)} user chars) call")
        kwargs = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": capped_tokens,
            "reasoning_format": "hidden",
            "reasoning_effort": "none",
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        try:
            response = await self._client.chat.completions.create(**kwargs)
        except Exception as e:
            logger.error(f"Groq call failed: {type(e).__name__}: {e}")
            raise RuntimeError("Note generation failed") from e

        text = response.choices[0].message.content
        usage = response.usage
        logger.info(
            f"LLM returned {len(text)} chars "
            f"(prompt={usage.prompt_tokens}, completion={usage.completion_tokens})"
        )
        if response.choices[0].finish_reason == "length":
            logger.error("LLM output hit max_tokens — JSON will be truncated and unparseable")
        return text
