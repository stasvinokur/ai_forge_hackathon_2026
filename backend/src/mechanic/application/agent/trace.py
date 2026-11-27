"""Сбор технической хронологии одного хода."""

import json
from collections.abc import Sequence
from hashlib import sha256
from time import monotonic

from pydantic import JsonValue

from mechanic.application.agent.events import AgentEvent
from mechanic.application.ports import (
    LLMAttempt,
    LLMMessage,
    LLMPort,
    LLMRequestError,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUsage,
)
from mechanic.domain.rules.privacy import JournalRedactor

TRACE_FIELD_LIMIT = 20_000
_TRUNCATED = " … [обрезано]"


def _bound(text: str) -> str:
    if len(text) <= TRACE_FIELD_LIMIT:
        return text
    return text[: TRACE_FIELD_LIMIT - len(_TRUNCATED)] + _TRUNCATED


def _usage(usage: LLMUsage | None) -> JsonValue:
    if usage is None:
        return None
    return {
        "prompt": usage.prompt,
        "completion": usage.completion,
        "cached_tokens": usage.cached_tokens,
        "cost": str(usage.cost) if usage.cost is not None else None,
    }


class TurnTrace:
    def __init__(self, redactor: JournalRedactor) -> None:
        self._redactor = redactor
        self._started = monotonic()
        self._rounds: list[JsonValue] = []
        self._events: list[JsonValue] = []
        self._pending: dict[str, dict[str, JsonValue]] = {}
        self.tool_count = 0
        self.failed = False

    @property
    def round_count(self) -> int:
        return len(self._rounds)

    def _text(self, value: str | None) -> str | None:
        return _bound(self._redactor.text(value)) if value is not None else None

    def _json(self, value: JsonValue) -> str:
        if isinstance(value, str):
            return _bound(self._redactor.text(value))
        try:
            return _bound(json.dumps(self._redactor.value(value), ensure_ascii=False))
        except RecursionError:
            return _TRUNCATED.strip()

    def _call(self, call: LLMToolCall) -> dict[str, JsonValue]:
        try:
            arguments: JsonValue = json.loads(call.arguments)
        except ValueError, RecursionError:
            arguments = call.arguments
        return {
            "id": self._text(call.id),
            "name": self._text(call.name),
            "arguments": self._json(arguments),
        }

    def _attempts(
        self, attempts: Sequence[LLMAttempt], *, completed: bool
    ) -> list[JsonValue]:
        entries: list[JsonValue] = []
        for number, attempt in enumerate(attempts, 1):
            entry: dict[str, JsonValue] = {
                "number": number,
                "latency_ms": round(attempt.latency_ms, 3),
                "usage": _usage(attempt.usage),
                "error": self._text(attempt.error),
            }
            if not completed or number != len(attempts):
                entry.update(
                    content=self._text(attempt.content),
                    reasoning=self._text(attempt.reasoning),
                    reasoning_field=self._text(attempt.reasoning_field),
                    tool_calls=[self._call(call) for call in attempt.tool_calls],
                )
            entries.append(entry)
        return entries

    def model_round(
        self,
        messages: Sequence[LLMMessage],
        choice: str,
        latency_ms: float,
        *,
        result: LLMResult | None = None,
        failure: BaseException | None = None,
    ) -> None:
        self._pending.clear()
        for call in result.tool_calls if result is not None else ():
            self._pending[call.id] = {
                **self._call(call),
                "result": None,
                "error": None,
            }
        error = failure if isinstance(failure, LLMRequestError) else None
        failure_message = None
        if failure is not None:
            failure_message = (
                str(error)
                if error is not None
                else f"Вызов модели завершился с ошибкой ({type(failure).__name__})."
            )
        self.failed |= failure is not None
        self.tool_count += len(result.tool_calls) if result is not None else 0
        self._rounds.append(
            {
                "number": len(self._rounds) + 1,
                "at_ms": self._elapsed(),
                "prompt_hash": sha256(
                    "\n".join(
                        item["content"] for item in messages if item["role"] == "system"
                    ).encode()
                ).hexdigest(),
                "tool_choice": self._text(choice),
                "latency_ms": round(latency_ms, 3),
                "usage": _usage(
                    result.usage
                    if result is not None
                    else error.usage
                    if error
                    else None
                ),
                "content": self._text(result.content) if result is not None else None,
                "reasoning": self._text(result.reasoning)
                if result is not None
                else None,
                "reasoning_field": self._text(result.reasoning_field)
                if result is not None
                else None,
                "tool_calls": list(self._pending.values()),
                "error": self._text(failure_message),
                "error_detail": self._text(
                    result.error_detail
                    if result is not None
                    else error.error_detail
                    if error
                    else None
                ),
                "attempts": self._attempts(
                    result.attempts
                    if result is not None
                    else error.attempts
                    if error
                    else (),
                    completed=result is not None,
                ),
            }
        )

    async def chat(
        self,
        llm: LLMPort,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool],
        choice: str,
    ) -> LLMResult:
        started = monotonic()
        try:
            result = await llm.chat(messages, tools, choice)
        except BaseException as error:
            self.model_round(
                messages, choice, (monotonic() - started) * 1000, failure=error
            )
            raise
        self.model_round(messages, choice, result.latency_ms, result=result)
        return result

    def tool_result(self, call: LLMToolCall, data: JsonValue) -> None:
        if tool := self._pending.get(call.id):
            tool["result"] = self._json(data)
            tool["at_ms"] = self._elapsed()
            if isinstance(data, dict) and isinstance(error := data.get("error"), str):
                tool["error"] = self._text(error)

    def action(self, name: str, data: JsonValue) -> None:
        self._events.append(
            {
                "name": name,
                "round": self.round_count or None,
                "at_ms": self._elapsed(),
                "data": self._json(data),
            }
        )

    def event(self, event: AgentEvent) -> None:
        if event.event == "tool_started" and event.tool_call_id is None:
            self.tool_count += 1
        if event.event == "answer":
            for tool in self._pending.values():
                if tool["name"] == "final_answer" and tool["result"] is not None:
                    tool["result"] = self._json(event.data)
        self.action(event.event, event.data)
        if event.removed_numbers or event.has_uncited_steps:
            self.action(
                "verifier_result",
                {
                    "removed_numbers": event.removed_numbers,
                    "has_uncited_steps": event.has_uncited_steps,
                },
            )

    def _elapsed(self) -> float:
        return round((monotonic() - self._started) * 1000, 3)

    def dump(self) -> dict[str, JsonValue]:
        return {"rounds": self._rounds, "events": self._events}
