"""Заглушка для режима без языковой модели."""

from collections.abc import Sequence
from decimal import Decimal

from mechanic.application.ports import LLMMessage, LLMResult, LLMTool, LLMUsage


class TemplateLLM:
    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        return LLMResult(
            content="Языковая модель отключена.",
            tool_calls=(),
            usage=LLMUsage(prompt=0, completion=0, cached_tokens=0, cost=Decimal(0)),
            latency_ms=0.0,
        )
