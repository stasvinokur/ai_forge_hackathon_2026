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
TRACE_TURN_BYTE_LIMIT = 256 * 1024
TRACE_TOOL_CALL_LIMIT = 32
TRACE_EVENT_LIMIT = 64
_SUMMARY_BYTES = 512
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


def _size(value: JsonValue) -> int:
    # Размер в том же представлении, в котором трейс записывается в SQLite.
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def _attempt_items(attempts: Sequence[LLMAttempt], *, completed: bool) -> int:
    return len(attempts) + sum(len(attempt.tool_calls) for attempt in (
        attempts[:-1] if completed else attempts
    ))


class TurnTrace:
    def __init__(self, redactor: JournalRedactor) -> None:
        self._redactor = redactor
        self._started = monotonic()
        self._rounds: list[JsonValue] = []
        self._events: list[JsonValue] = []
        self._pending: dict[str, dict[str, JsonValue]] = {}
        self._bytes = _size({"rounds": [], "events": []})
        self._round_count = 0
        self._event_round: int | None = None
        self._saved_calls = 0
        self._skipped = 0
        self.tool_count = 0
        self.failed = False

    @property
    def round_count(self) -> int:
        return self._round_count

    def _reserve(self, size: int, *, items: int = 1) -> bool:
        if self._bytes + size > TRACE_TURN_BYTE_LIMIT - _SUMMARY_BYTES:
            self._skipped += items
            return False
        self._bytes += size
        return True

    def _append(self, entries: list[JsonValue], entry: JsonValue, *, items: int = 1) -> bool:
        if not self._reserve(_size(entry) + (2 if entries else 0), items=items):
            return False
        entries.append(entry)
        return True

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

    def _record_calls(
        self, entries: list[JsonValue], calls: Sequence[LLMToolCall], *, pending: bool = False
    ) -> None:
        for index, call in enumerate(calls):
            remaining = len(calls) - index
            if self._saved_calls == TRACE_TOOL_CALL_LIMIT:
                self._skipped += remaining
                break
            entry = self._call(call)
            if pending:
                entry.update(result=None, error=None)
            if not self._append(entries, entry, items=remaining):
                break
            self._saved_calls += 1
            if pending:
                self._pending[call.id] = entry

    def _record_attempts(
        self, entries: list[JsonValue], attempts: Sequence[LLMAttempt], *, completed: bool
    ) -> None:
        for number, attempt in enumerate(attempts, 1):
            calls: list[JsonValue] = []
            entry: dict[str, JsonValue] = {
                "number": number,
                "latency_ms": round(attempt.latency_ms, 3),
                "usage": _usage(attempt.usage),
                "error": self._text(attempt.error),
            }
            has_payload = not completed or number != len(attempts)
            if has_payload:
                entry.update(
                    content=self._text(attempt.content),
                    reasoning=self._text(attempt.reasoning),
                    reasoning_field=self._text(attempt.reasoning_field),
                    tool_calls=calls,
                )
            if not self._append(entries, entry):
                self._skipped += _attempt_items(attempts[number - 1 :], completed=completed) - 1
                break
            if has_payload:
                self._record_calls(calls, attempt.tool_calls)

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
        self._round_count += 1
        self._event_round = None
        error = failure if isinstance(failure, LLMRequestError) else None
        failure_message = None
        if failure is not None:
            failure_message = (
                str(error)
                if error is not None
                else f"Вызов модели завершился с ошибкой ({type(failure).__name__})."
            )
        self.failed |= failure is not None
        calls = result.tool_calls if result is not None else ()
        attempts = result.attempts if result is not None else error.attempts if error else ()
        self.tool_count += len(calls)
        call_entries: list[JsonValue] = []
        attempt_entries: list[JsonValue] = []
        if not self._append(
            self._rounds,
            {
                "number": self.round_count,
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
                "tool_calls": call_entries,
                "error": self._text(failure_message),
                "error_detail": self._text(
                    result.error_detail
                    if result is not None
                    else error.error_detail
                    if error
                    else None
                ),
                "attempts": attempt_entries,
            },
        ):
            self._skipped += len(calls) + _attempt_items(attempts, completed=result is not None)
            return
        self._event_round = self.round_count
        self._record_calls(call_entries, calls, pending=True)
        self._record_attempts(attempt_entries, attempts, completed=result is not None)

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
            updates: dict[str, JsonValue] = {"result": self._json(data), "at_ms": self._elapsed()}
            if isinstance(data, dict) and isinstance(error := data.get("error"), str):
                updates["error"] = self._text(error)
            self._update_tool(tool, updates)

    def _update_tool(self, tool: dict[str, JsonValue], updates: dict[str, JsonValue]) -> None:
        if self._reserve(_size({**tool, **updates}) - _size(tool)):
            tool.update(updates)

    def action(self, name: str, data: JsonValue) -> None:
        if len(self._events) == TRACE_EVENT_LIMIT - 1:
            self._skipped += 1
            return
        self._append(
            self._events,
            {
                "name": name,
                "round": self._event_round,
                "at_ms": self._elapsed(),
                "data": self._json(data),
            },
        )

    def event(self, event: AgentEvent) -> None:
        if event.event == "tool_started" and event.tool_call_id is None:
            self.tool_count += 1
        if event.event == "answer":
            for tool in self._pending.values():
                if tool["name"] == "final_answer" and tool["result"] is not None:
                    self._update_tool(tool, {"result": self._json(event.data)})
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
        events = self._events
        if self._skipped:
            events = [
                {
                    "name": f"Пропущено элементов трейса — {self._skipped}",
                    "round": None,
                    "at_ms": 0,
                    "data": self._json({"skipped": self._skipped}),
                },
                *events,
            ]
        return {"rounds": self._rounds, "events": events}
