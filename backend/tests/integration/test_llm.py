import json
import logging
from collections.abc import Callable
from contextlib import aclosing
from decimal import Decimal
from typing import Literal

import httpx
import pytest
from pydantic import BaseModel, SecretStr
from pydantic_settings import SettingsConfigDict

from mechanic.application.errors import ContractError, ExternalServiceError
from mechanic.application.ports import (
    LLMMessage,
    LLMPort,
    LLMTool,
    LLMToolCall,
    LLMUnavailableError,
    LLMUsage,
)
from mechanic.infrastructure.llm import OllamaOpenAICompatLLM, TemplateLLM
from mechanic.infrastructure.llm.ollama import OllamaContractError, OllamaRequestError
from mechanic.infrastructure.settings import Settings


class TestSettings(Settings):
    __test__ = False
    model_config = SettingsConfigDict(env_file=None, env_prefix="TASK16_TEST_")


class FinalAnswer(BaseModel):
    kind: Literal["direct", "diagnostic"]
    answer: str


class SearchManual(BaseModel):
    query: str


_FINAL = LLMTool("final_answer", "Передать итоговый ответ.", FinalAnswer)
_SEARCH = LLMTool("search_manual", "Найти руководство.", SearchManual)
_PROMPT: tuple[LLMMessage, ...] = ({"role": "user", "content": "Найди регламент."},)
_FINAL_ARGS = '{"kind":"direct","answer":"Готово."}'
_USAGE = LLMUsage(100, 20, 25, Decimal("0.00004665"))


def _mock_adapter(
    handler: Callable[[httpx.Request], httpx.Response], settings: Settings | None = None
) -> OllamaOpenAICompatLLM:
    return OllamaOpenAICompatLLM(
        settings or TestSettings(), transport=httpx.MockTransport(handler)
    )


def _completion(
    *,
    content: str | None = None,
    tool: str | None = None,
    args: str = "{}",
    usage: bool = True,
    cached: int | None = 25,
    extra_call: dict[str, object] | None = None,
    reasoning_field: str | None = None,
) -> httpx.Response:
    message: dict[str, object] = {"role": "assistant", "content": content}
    if reasoning_field is not None:
        message[reasoning_field] = "Модель анализирует запрос."
    if tool is not None:
        calls: list[dict[str, object]] = [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": tool, "arguments": args},
            }
        ]
        if extra_call is not None:
            calls.append(extra_call)
        message["tool_calls"] = calls
    payload: dict[str, object] = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": "deepseek-v4.1-flash",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if tool else "stop",
                "message": message,
            }
        ],
    }
    if usage:
        tokens: dict[str, object] = {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
        }
        if cached is not None:
            tokens["prompt_tokens_details"] = {"cached_tokens": cached}
        payload["usage"] = tokens
    return httpx.Response(200, json=payload)


@pytest.mark.asyncio
async def test_chat_parses_tool_call_and_usage_and_replays_tool_history() -> None:
    args = '{"query":"Регламент"}'
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return _completion(tool="search_manual", args=args)
        return _completion(content="Регламент найден.", cached=None)

    async with aclosing(
        _mock_adapter(handle, TestSettings(llm_timeout_s=7))
    ) as adapter:
        port: LLMPort = adapter
        first = await port.chat(_PROMPT, [_SEARCH], "required")
        history: list[LLMMessage] = [
            {"role": "system", "content": "Ты помощник механика."},
            *_PROMPT,
            {
                "role": "assistant",
                "content": first.content,
                "tool_calls": first.tool_calls,
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "Есть совпадение."},
        ]
        second = await port.chat(history)

    assert len(requests) == 2
    assert str(requests[0].url) == "http://localhost:11434/v1/chat/completions"
    assert requests[0].headers["Authorization"] == "Bearer ollama"
    assert requests[0].extensions["timeout"]["read"] == 7
    first_body = json.loads(requests[0].content)
    assert first_body["model"] == "deepseek-v4.1-flash:cloud"
    assert first_body["tool_choice"] == "required"
    assert (
        first_body["tools"][0]["function"]["parameters"]
        == SearchManual.model_json_schema()
    )
    assert first_body["reasoning_effort"] == "none"
    assert "response_format" not in first_body
    assert first.content is None
    assert first.tool_calls == (LLMToolCall("call_1", "search_manual", args),)
    assert first.usage == LLMUsage(100, 20, 25, Decimal("0.00004665"))
    assert first.latency_ms >= 0

    second_body = json.loads(requests[1].content)
    assert "tools" not in second_body
    assert second_body["messages"][-2]["tool_calls"] == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "search_manual", "arguments": args},
        }
    ]
    assert second_body["messages"][-1] == history[-1]
    assert second.content == "Регламент найден."
    assert second.tool_calls == ()
    assert second.usage == LLMUsage(100, 20, 0, Decimal("0.000054"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("invalid_args", "problem"),
    [("{", "json_invalid"), ('{"kind":"direct"}', "answer (missing)")],
)
async def test_invalid_final_answer_is_corrected_once(
    invalid_args: str, problem: str
) -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return _completion(
            tool="final_answer",
            args=invalid_args if len(requests) == 1 else _FINAL_ARGS,
        )

    async with aclosing(_mock_adapter(handle)) as adapter:
        result = await adapter.chat(_PROMPT, [_FINAL, _SEARCH])

    assert len(requests) == 2
    retry_body = json.loads(requests[1].content)
    assert retry_body["messages"][:-1] == list(_PROMPT)
    assert problem in retry_body["messages"][-1]["content"]
    assert retry_body["tool_choice"] == {
        "type": "function",
        "function": {"name": "final_answer"},
    }
    assert [tool["function"]["name"] for tool in retry_body["tools"]] == [
        "final_answer"
    ]
    assert "response_format" not in retry_body
    assert result.tool_calls == (LLMToolCall("call_1", "final_answer", _FINAL_ARGS),)
    assert result.attempt_usages == (_USAGE, _USAGE)
    assert len(result.attempts) == 2
    assert result.attempts[0].error is not None and problem in result.attempts[0].error
    assert result.attempts[0].tool_calls[0].arguments == invalid_args
    assert result.attempts[1].error is None
    assert result.usage == LLMUsage(200, 40, 50, Decimal("0.0000933"))
    assert result.error_detail is not None and problem in result.error_detail


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["reasoning", "reasoning_content", "thinking"])
@pytest.mark.parametrize("effort", ["none", "low"])
async def test_openai_compatible_reasoning_fields(
    field: str, effort: Literal["none", "low"]
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["reasoning_effort"] == effort
        return _completion(content="Готово.", reasoning_field=field)

    async with aclosing(_mock_adapter(handle, TestSettings(llm_reasoning_effort=effort))) as adapter:
        result = await adapter.chat(_PROMPT)

    assert result.reasoning == ("Модель анализирует запрос." if effort == "low" else None)
    assert result.reasoning_field == (field if effort == "low" else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("retry_tool", ["final_answer", None])
async def test_invalid_final_answer_has_no_third_attempt(
    retry_tool: str | None,
) -> None:
    responses = iter([_completion(tool="final_answer"), _completion(tool=retry_tool)])

    async with aclosing(_mock_adapter(lambda _: next(responses))) as adapter:
        with pytest.raises(
            OllamaContractError, match="не исправил итоговый ответ"
        ) as raised:
            await adapter.chat(_PROMPT, [_FINAL])

    assert isinstance(raised.value, ContractError)
    assert raised.value.attempt_usages == (_USAGE, _USAGE)
    assert raised.value.usage == LLMUsage(200, 40, 50, Decimal("0.0000933"))
    assert raised.value.error_detail
    assert next(responses, None) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "extra_call",
    [
        {"type": "function", "function": {"name": "search_manual", "arguments": "{}"}},
        {"type": "custom", "custom": {"name": "code", "input": ""}},
    ],
)
async def test_final_answer_rejects_other_tool_calls(
    extra_call: dict[str, object],
) -> None:
    extra_call = {"id": "call_2", **extra_call}
    responses = iter(
        _completion(
            tool="final_answer", args=_FINAL_ARGS, extra_call=extra_call, usage=usage
        )
        for usage in (True, False)
    )

    async with aclosing(_mock_adapter(lambda _: next(responses))) as adapter:
        with pytest.raises(OllamaContractError, match="один вызов") as raised:
            await adapter.chat(_PROMPT, [_FINAL, _SEARCH], "final_answer")

    assert raised.value.attempt_usages == (_USAGE, None)
    assert next(responses, None) is None


@pytest.mark.asyncio
async def test_auto_preserves_mixed_tool_batch_for_the_agent() -> None:
    search = {
        "type": "function",
        "id": "call_2",
        "function": {"name": "search_manual", "arguments": '{"query":"Регламент"}'},
    }
    async with aclosing(
        _mock_adapter(
            lambda _: _completion(
                tool="final_answer", args=_FINAL_ARGS, extra_call=search
            )
        )
    ) as adapter:
        response = await adapter.chat(_PROMPT, [_FINAL, _SEARCH])
    assert [(call.id, call.name) for call in response.tool_calls] == [
        ("call_1", "final_answer"),
        ("call_2", "search_manual"),
    ]
    assert response.attempt_usages == (_USAGE,)


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_choices", [False, True])
async def test_missing_required_final_answer_is_retried_once(
    empty_choices: bool,
) -> None:
    first = _completion(tool="search_manual", usage=False).json()
    if empty_choices:
        first["choices"] = []
    responses = iter(
        [
            httpx.Response(200, json=first),
            _completion(tool="final_answer", args=_FINAL_ARGS),
        ]
    )
    async with aclosing(_mock_adapter(lambda _: next(responses))) as adapter:
        result = await adapter.chat(_PROMPT, [_FINAL, _SEARCH], "final_answer")

    assert result.tool_calls == (LLMToolCall("call_1", "final_answer", _FINAL_ARGS),)
    assert result.attempt_usages == (None, _USAGE)
    assert result.usage == LLMUsage(100, 20, 25, None)
    assert next(responses, None) is None


@pytest.mark.asyncio
async def test_usage_is_preserved_when_response_has_no_choices() -> None:
    response = _completion().json()
    response["choices"] = []
    async with aclosing(
        _mock_adapter(lambda _: httpx.Response(200, json=response))
    ) as adapter:
        with pytest.raises(OllamaContractError, match="не вернул ответ") as raised:
            await adapter.chat(_PROMPT)

    assert raised.value.attempt_usages == (_USAGE,)


@pytest.mark.asyncio
async def test_usage_is_preserved_when_retry_fails_at_http_level() -> None:
    responses = iter([_completion(tool="final_answer"), httpx.Response(503)])
    async with aclosing(_mock_adapter(lambda _: next(responses))) as adapter:
        with pytest.raises(OllamaRequestError, match="HTTP 503") as raised:
            await adapter.chat(_PROMPT, [_FINAL])

    assert raised.value.attempt_usages == (_USAGE, None)


@pytest.mark.asyncio
async def test_missing_usage_and_unpriced_model_are_not_priced_as_free() -> None:
    incomplete = _completion().json()
    incomplete["usage"] = {}
    responses = iter(
        [_completion(usage=False), httpx.Response(200, json=incomplete), _completion()]
    )
    settings = TestSettings(llm_model="local-model")
    async with aclosing(_mock_adapter(lambda _: next(responses), settings)) as adapter:
        unknown = await adapter.chat(_PROMPT)
        assert unknown.attempt_usages == (None,)
        assert unknown.usage.cost is None
        assert (await adapter.chat(_PROMPT)).attempt_usages == (None,)
        unpriced = await adapter.chat(_PROMPT)
        assert unpriced.attempt_usages == (LLMUsage(100, 20, 25, None),)


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_key", [False, True])
async def test_authorization_is_masked_in_debug_and_http_errors(
    caplog: pytest.LogCaptureFixture, explicit_key: bool
) -> None:
    fake_key = "fake-test-secret"
    other_fake_key = "another-fake-test-secret"
    settings = TestSettings(
        llm_base_url="https://ollama.com/v1",
        llm_api_key=SecretStr(fake_key) if explicit_key else None,
        ollama_api_key=SecretStr(other_fake_key if explicit_key else fake_key),
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://ollama.com/v1/chat/completions"
        assert request.headers["Authorization"] == f"Bearer {fake_key}"
        return httpx.Response(401, json={"error": f"Отклонён Bearer {fake_key}"})

    with caplog.at_level(logging.DEBUG):
        async with aclosing(_mock_adapter(handle, settings)) as adapter:
            with pytest.raises(ExternalServiceError, match="HTTP 401") as raised:
                await adapter.chat(_PROMPT)

    assert "authorization" in caplog.text.lower()
    assert "[secure]" in caplog.text
    assert fake_key not in caplog.text
    assert other_fake_key not in caplog.text
    assert fake_key not in str(raised.value)
    assert raised.value.__context__ is None


@pytest.mark.asyncio
async def test_template_llm() -> None:
    port: LLMPort = TemplateLLM()
    with pytest.raises(LLMUnavailableError, match="модель отключена"):
        await port.chat(_PROMPT, [_FINAL])


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["timeout", "missing_model"])
async def test_ollama_reports_unavailable_model(failure: str) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout", request=request)
        return httpx.Response(404, json={"error": "model not found"})

    async with aclosing(_mock_adapter(handle)) as adapter:
        with pytest.raises(LLMUnavailableError):
            await adapter.chat(_PROMPT)
