"""Заглушка для режима без языковой модели."""

from collections.abc import Sequence

from mechanic.application.ports import (
    LLMMessage,
    LLMResult,
    LLMTool,
    LLMUnavailableError,
)


class TemplateLLM:
    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        raise LLMUnavailableError("Языковая модель отключена.")
