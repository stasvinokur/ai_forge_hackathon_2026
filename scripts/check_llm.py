"""Проверка моделей Ollama без вывода ключей и ответов API."""

import json
from collections.abc import Callable

import httpx
from pydantic import SecretStr

from mechanic.infrastructure.settings import Settings

CLOUD_URL = "https://ollama.com/v1/chat/completions"
CLOUD_MODEL = "deepseek-v4.1-flash"


def bearer_header(key: SecretStr | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}


def check_local(client: httpx.Client, settings: Settings) -> str | None:
    response = client.get(f"{settings.embed_base_url.rstrip('/')}/api/tags")
    response.raise_for_status()
    model = settings.embed_model
    names = {model} if ":" in model else {model, f"{model}:latest"}
    if any(entry["name"] in names for entry in response.json()["models"]):
        return None
    return "модель EMBED_MODEL отсутствует"


def check_cloud(client: httpx.Client, settings: Settings) -> str | None:
    if not settings.ollama_api_key:
        return "OLLAMA_API_KEY не задан"
    return request_tool_call(
        client, CLOUD_URL, CLOUD_MODEL, settings.ollama_api_key, require_usage=True
    )


def check_tool_call(client: httpx.Client, settings: Settings) -> str | None:
    url = httpx.URL(f"{settings.llm_base_url.rstrip('/')}/chat/completions")
    key = settings.llm_api_key
    if not key and (url.scheme, url.host, url.port) == ("https", "ollama.com", None):
        key = settings.ollama_api_key
    return request_tool_call(client, url, settings.llm_model, key)


def request_tool_call(
    client: httpx.Client,
    url: str | httpx.URL,
    model: str,
    key: SecretStr | None,
    *,
    require_usage: bool = False,
) -> str | None:
    tool_name = "check_connection"
    response = client.post(
        url,
        headers=bearer_header(key),
        json={
            "model": model,
            "messages": [
                {"role": "user", "content": f"Вызови {tool_name} без аргументов."}
            ],
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "description": "Проверить возможность вызова инструмента.",
                        "parameters": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    },
                }
            ],
            "temperature": 0,
        },
    )
    response.raise_for_status()
    payload = response.json()
    message = payload["choices"][0]["message"]
    for call in message.get("tool_calls") or []:
        if (
            call["type"] == "function"
            and call["function"]["name"] == tool_name
            and json.loads(call["function"]["arguments"]) == {}
        ):
            if require_usage and not isinstance(payload.get("usage"), dict):
                return "в ответе отсутствует статистика usage"
            return None
    return "модель не вернула ожидаемый вызов инструмента"


def report(label: str, check: Callable[[], str | None], *, optional: bool = False) -> bool:
    try:
        failure = check()
    except httpx.HTTPStatusError as error:
        failure = f"HTTP {error.response.status_code}"
    except httpx.TimeoutException:
        failure = "истекло время ожидания"
    except httpx.RequestError:
        failure = "ошибка соединения"
    except (
        httpx.InvalidURL,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
    ):
        failure = "некорректный адрес или формат ответа"
    except Exception:  # noqa: BLE001
        # Текст непредвиденной ошибки может содержать данные запроса или ответа.
        failure = "не удалось выполнить проверку"

    if failure is None:
        print(f"OK   {label}")
        return True
    print(f"{'WARN' if optional else 'FAIL'} {label} — {failure}")
    return optional


def main() -> int:
    failure_message = "FAIL Настройки Ollama — не удалось загрузить конфигурацию"
    try:
        settings = Settings()
        failure_message = (
            "FAIL HTTP-клиент Ollama — не удалось подготовить или закрыть соединение"
        )
        with httpx.Client(timeout=settings.llm_timeout_s) as client:
            results = [
                report(
                    "Локальный Ollama (/api/tags и EMBED_MODEL)",
                    lambda: check_local(client, settings),
                ),
                report(
                    "Выбранный маршрут чата (LLM_MODEL через LLM_BASE_URL)",
                    lambda: check_tool_call(client, settings),
                ),
                report(
                    "Прямой вызов облака Ollama (инструмент и usage)",
                    lambda: check_cloud(client, settings),
                    optional=True,
                ),
            ]
    except Exception:  # noqa: BLE001
        # Исключения настроек и прокси могут содержать учётные данные.
        print(failure_message)
        return 1
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
