import json
from decimal import Decimal

import pytest

from mechanic.application.agent.trace import TurnTrace
from mechanic.application.ports import LLMAttempt, LLMResult, LLMToolCall, LLMUsage
from mechanic.domain.rules.privacy import JournalRedactor


def test_m9_trace_redacts_sensitive_json_property_names() -> None:
    trace = TurnTrace(JournalRedactor())
    call = LLMToolCall(
        "search",
        "search_manual",
        '{"query":"масляный фильтр","unknown":{"trace@example.test":"тест"}}',
    )
    trace.model_round(
        (), "auto", 1, result=LLMResult(None, (call,), LLMUsage(1, 1, 0, Decimal(0)), 1)
    )
    encoded = json.dumps(trace.dump(), ensure_ascii=False)
    assert "trace@example.test" not in encoded
    assert "query" in encoded and "масляный фильтр" in encoded


@pytest.mark.parametrize("payload", ["данные", "я" * 11_000])
def test_m9_trace_limits_turn_bytes_calls_and_events(payload: str) -> None:
    trace = TurnTrace(JournalRedactor())
    usage = LLMUsage(1, 1, 0, Decimal(0))
    calls = tuple(
        LLMToolCall(
            str(number),
            "search_manual",
            json.dumps({"query": payload}, ensure_ascii=False),
        )
        for number in range(40)
    )
    attempts = (LLMAttempt(1, usage, tool_calls=calls), LLMAttempt(1, usage))
    trace.model_round(
        (), "auto", 1, result=LLMResult(None, calls, usage, 1, attempts=attempts)
    )
    for call in calls:
        trace.tool_result(call, {"rows": [payload]})
    for _ in range(100):
        trace.action("tool_result", {"rows": [payload]})

    data = trace.dump()
    assert len(json.dumps(data, ensure_ascii=False).encode("utf-8")) <= 256 * 1024
    rounds, events = data["rounds"], data["events"]
    assert isinstance(rounds, list) and isinstance(events, list)
    (model_round,) = rounds
    assert isinstance(model_round, dict)
    tool_calls, attempts_saved = model_round["tool_calls"], model_round["attempts"]
    assert isinstance(tool_calls, list) and isinstance(attempts_saved, list)
    saved_calls = len(tool_calls)
    for attempt in attempts_saved:
        assert isinstance(attempt, dict)
        attempt_calls = attempt.get("tool_calls", [])
        assert isinstance(attempt_calls, list)
        saved_calls += len(attempt_calls)
    assert 0 < saved_calls <= 32 and trace.tool_count == 40
    assert len(events) <= 64
    summary, *saved_events = events
    assert isinstance(summary, dict) and isinstance(summary["data"], str)
    skipped = json.loads(summary["data"])["skipped"]
    skipped_results = sum(isinstance(call, dict) and call["result"] is None for call in tool_calls)
    assert skipped == 80 - saved_calls + 100 - len(saved_events) + 2 - len(attempts_saved) + skipped_results
    assert str(skipped) in str(summary["name"])
