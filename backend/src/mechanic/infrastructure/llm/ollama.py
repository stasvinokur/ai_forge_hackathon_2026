"""Адаптер Ollama через OpenAI Chat Completions."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from time import perf_counter

import httpx
from openai import (
    APIError,
    APIResponseValidationError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    omit,
)
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionFunctionToolParam,
    ChatCompletionMessage,
    ChatCompletionMessageParam,
    ChatCompletionToolChoiceOptionParam,
)
from pydantic import BaseModel, ValidationError

from mechanic.application.agent.tools import validation_detail
from mechanic.application.errors import ContractError
from mechanic.application.ports import (
    LLMAttempt,
    LLMMessage,
    LLMRequestError,
    LLMResult,
    LLMTool,
    LLMToolCall,
    LLMUnavailableError,
    LLMUsage,
)
from mechanic.infrastructure.llm.pricing import load_pricing
from mechanic.infrastructure.settings import Settings

_FINAL_ANSWER = "final_answer"
_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OllamaResult(LLMResult):
    """В usage суммируются известные токены, в attempt_usages None означает неизвестный расход."""

    attempt_usages: tuple[LLMUsage | None, ...]


class OllamaRequestError(LLMRequestError):
    """Ошибка запроса с данными о расходе по каждой попытке."""

    attempt_usages: tuple[LLMUsage | None, ...] = ()


class OllamaContractError(OllamaRequestError, ContractError):
    """Ошибка контракта Ollama с данными о расходе."""


class OllamaUnavailableError(OllamaRequestError, LLMUnavailableError):
    """Ollama не смогла предоставить доступ к модели."""


async def _log_request(request: httpx.Request) -> None:
    # repr(httpx.Headers) автоматически скрывает значение Authorization.
    headers = httpx.Headers({"Authorization": request.headers["Authorization"]})
    _log.debug("Запрос к Ollama %s %s", request.method, repr(headers))


def _encode_message(message: LLMMessage) -> ChatCompletionMessageParam:
    if message["role"] == "assistant":
        return {
            "role": "assistant",
            "content": message["content"] or "",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in message.get("tool_calls", ())
            ],
        }
    if message["role"] == "tool":
        return {
            "role": "tool",
            "tool_call_id": message["tool_call_id"],
            "content": message["content"],
        }
    if message["role"] == "system":
        return {"role": "system", "content": message["content"]}
    return {"role": "user", "content": message["content"]}


def _encode_tool(tool: LLMTool) -> ChatCompletionFunctionToolParam:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters.model_json_schema(),
        },
    }


def _encode_tool_choice(choice: str) -> ChatCompletionToolChoiceOptionParam:
    if choice in ("auto", "none", "required"):
        return choice
    return {"type": "function", "function": {"name": choice}}


def _read_message(
    response: ChatCompletion,
) -> tuple[ChatCompletionMessage, tuple[LLMToolCall, ...], int] | None:
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        return None
    message = getattr(choices[0], "message", None)
    if not isinstance(message, ChatCompletionMessage):
        return None
    tool_calls = message.tool_calls or ()
    try:
        calls = tuple(
            LLMToolCall(
                id=call.id, name=call.function.name, arguments=call.function.arguments
            )
            for call in tool_calls
            if call.type == "function"
        )
    except AttributeError, TypeError:
        return None
    return (
        message,
        calls,
        len(tool_calls) + int(message.function_call is not None),
    )


def _reasoning(message: ChatCompletionMessage) -> tuple[str | None, str | None]:
    extra = message.model_extra or {}
    for field in ("reasoning", "reasoning_content", "thinking"):
        if isinstance(value := extra.get(field), str) and value.strip():
            return value, field
    return None, None


def _final_answer_error(
    calls: Sequence[LLMToolCall], tool_count: int, schema: type[BaseModel]
) -> str | None:
    if tool_count != 1 or len(calls) != 1 or calls[0].name != _FINAL_ANSWER:
        return "Ожидался один вызов инструмента final_answer."
    try:
        schema.model_validate_json(calls[0].arguments, strict=True)
    except ValidationError as error:
        return f"Аргументы final_answer не прошли проверку ({validation_detail(error, schema)})."
    return None


def _total_usage(attempts: Sequence[LLMUsage | None]) -> LLMUsage:
    known = [usage for usage in attempts if usage is not None]
    costs = [usage.cost for usage in known if usage.cost is not None]
    return LLMUsage(
        prompt=sum(usage.prompt for usage in known),
        completion=sum(usage.completion for usage in known),
        cached_tokens=sum(usage.cached_tokens for usage in known),
        cost=sum(costs, Decimal(0)) if len(costs) == len(attempts) else None,
    )


class OllamaOpenAICompatLLM:
    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._model = settings.llm_model
        self._reasoning_effort = settings.llm_reasoning_effort
        url = httpx.URL(settings.llm_base_url)
        direct_cloud = (url.scheme, url.host, url.port) == ("https", "ollama.com", None)
        key = settings.llm_api_key or (
            settings.ollama_api_key if direct_cloud else None
        )
        pricing = load_pricing(settings.llm_pricing_path)
        self._pricing = pricing.get(self._model)
        if self._pricing is None and direct_cloud:
            self._pricing = pricing.get(f"{self._model}:cloud") or pricing.get(
                f"{self._model}-cloud"
            )

        http_client = httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            event_hooks={"request": [_log_request]},
        )
        self._client = AsyncOpenAI(
            base_url=settings.llm_base_url,
            api_key=key.get_secret_value() if key else "ollama",
            timeout=settings.llm_timeout_s,
            max_retries=0,
            # SDK поддерживает httpx во время выполнения, но аннотирует httpx2.
            http_client=http_client,  # pyright: ignore[reportArgumentType]
        )

    async def aclose(self) -> None:
        await self._client.close()

    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> OllamaResult:
        start = perf_counter()
        attempts: list[LLMAttempt] = []
        validation_errors: list[str] = []
        final_tool = next((tool for tool in tools if tool.name == _FINAL_ANSWER), None)
        try:
            while True:
                attempt_started = perf_counter()
                try:
                    response = await self._complete(messages, tools, tool_choice)
                except OllamaRequestError as error:
                    attempts.append(
                        LLMAttempt(
                            (perf_counter() - attempt_started) * 1000,
                            None,
                            error=str(error),
                        )
                    )
                    raise
                parsed = _read_message(response)
                message, calls, tool_count = parsed if parsed else (None, (), 0)
                reasoning, field = (
                    _reasoning(message)
                    if message is not None and self._reasoning_effort != "none"
                    else (None, None)
                )
                attempt = LLMAttempt(
                    (perf_counter() - attempt_started) * 1000,
                    self._usage(response),
                    message.content if message is not None else None,
                    calls,
                    reasoning,
                    field,
                )
                attempts.append(attempt)
                if parsed is None and tool_choice != _FINAL_ANSWER:
                    raise OllamaContractError("Ollama не вернул ответ модели.")

                if tool_choice != _FINAL_ANSWER:
                    if tool_count != len(calls) or len(
                        {call.id for call in calls}
                    ) != len(calls):
                        raise OllamaContractError(
                            "Ollama вернул некорректный набор вызовов."
                        )
                    # Смешанный раунд принадлежит агенту: он сначала вернёт модели
                    # результаты всех вызовов в исходном порядке.
                    if len(calls) != 1 or calls[0].name != _FINAL_ANSWER:
                        break
                if final_tool is None:
                    raise OllamaContractError("Инструмент final_answer не объявлен.")
                error = _final_answer_error(calls, tool_count, final_tool.parameters)
                if error is None:
                    break
                attempts[-1] = replace(attempt, error=error)
                validation_errors.append(error)
                if len(attempts) == 2:
                    raise OllamaContractError(
                        f"Ollama не исправил итоговый ответ. {error}"
                    )

                # Невалидный JSON предыдущего вызова нельзя проигрывать в истории.
                correction: LLMMessage = {
                    "role": "user",
                    "content": (
                        f"{error} Вызови только final_answer с аргументами по схеме. "
                        "Для direct заполни только sections.answer. "
                        "Для diagnostic заполни sections.observations и нужные разделы."
                    ),
                }
                messages = [*messages, correction]
                tools = [final_tool]
                tool_choice = _FINAL_ANSWER
        except OllamaRequestError as error:
            if attempts[-1].error is None:
                attempts[-1] = replace(attempts[-1], error=str(error))
            error.attempts = tuple(attempts)
            error.attempt_usages = tuple(item.usage for item in attempts)
            error.usage = _total_usage(error.attempt_usages)
            error.error_detail = " ".join(dict.fromkeys(validation_errors)) or None
            raise

        usages = tuple(item.usage for item in attempts)
        return OllamaResult(
            attempt.content,
            attempt.tool_calls,
            _total_usage(usages),
            (perf_counter() - start) * 1000,
            usages,
            error_detail=" ".join(dict.fromkeys(validation_errors)) or None,
            reasoning=attempt.reasoning,
            reasoning_field=attempt.reasoning_field,
            attempts=tuple(attempts),
        )

    async def _complete(
        self, messages: Sequence[LLMMessage], tools: Sequence[LLMTool], tool_choice: str
    ) -> ChatCompletion:
        try:
            return await self._client.chat.completions.create(
                model=self._model,
                messages=[_encode_message(message) for message in messages],
                tools=[_encode_tool(tool) for tool in tools] if tools else omit,
                tool_choice=_encode_tool_choice(tool_choice) if tools else omit,
                extra_body={"reasoning_effort": self._reasoning_effort},
            )
        except APITimeoutError:
            failure = OllamaUnavailableError("Истекло время ожидания ответа Ollama.")
        except APIStatusError as error:
            failure = OllamaUnavailableError(f"Ollama вернул HTTP {error.status_code}.")
        except APIResponseValidationError, ValueError:
            failure = OllamaContractError("Ollama вернул ответ в неверном формате.")
        except APIError:
            failure = OllamaUnavailableError("Не удалось получить ответ Ollama.")
        raise failure

    def _usage(self, response: ChatCompletion) -> LLMUsage | None:
        if not isinstance(response, ChatCompletion) or response.usage is None:
            return None

        usage = response.usage
        prompt = getattr(usage, "prompt_tokens", None)
        completion = getattr(usage, "completion_tokens", None)
        if type(prompt) is not int or type(completion) is not int:
            return None
        cached = getattr(usage.prompt_tokens_details, "cached_tokens", None)
        cached = min(prompt, max(0, cached)) if type(cached) is int else 0
        cost = self._pricing.cost(prompt, completion, cached) if self._pricing else None
        return LLMUsage(
            prompt=prompt, completion=completion, cached_tokens=cached, cost=cost
        )
