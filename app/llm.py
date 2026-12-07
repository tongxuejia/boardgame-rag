"""OpenAI 兼容的流式模型客户端。"""

from __future__ import annotations

from typing import AsyncIterator, Protocol, Sequence

from app.config import Settings


class LLM(Protocol):
    def stream(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]: ...


class OpenAICompatibleLLM:
    def __init__(self, settings: Settings) -> None:
        from openai import AsyncOpenAI

        self._model = settings.llm_model
        self._client = AsyncOpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout=settings.llm_timeout_seconds,
        )

    async def stream(self, messages: Sequence[dict[str, str]]) -> AsyncIterator[str]:
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=list(messages),
            stream=True,
            temperature=0,
        )
        async for chunk in response:
            if not chunk.choices:
                continue
            content = chunk.choices[0].delta.content
            if content:
                yield content
