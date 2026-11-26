"""Проверки SQLite, загруженного индекса и внешних сервисов."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic

import httpx

from mechanic.application.readiness import ReadinessCheck
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.settings import Settings


@dataclass(frozen=True)
class _Probe:
    name: str
    critical: bool
    run: Callable[[], Awaitable[tuple[bool, str]]]


async def _run_check(probe: _Probe) -> ReadinessCheck:
    started = monotonic()
    try:
        async with asyncio.timeout(1):
            ok, detail = await probe.run()
    except TimeoutError, httpx.TimeoutException:
        ok, detail = False, "Нет ответа за 1 с."
    except Exception:  # noqa: BLE001 — отказ одной проверки не прерывает отчёт.
        ok, detail = False, "Проверка завершилась ошибкой."
    return ReadinessCheck(
        name=probe.name,
        ok=ok,
        critical=probe.critical,
        detail=detail,
        latency_ms=round((monotonic() - started) * 1000),
    )


def _model_tag(name: str) -> str:
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


class DependencyReadiness:
    def __init__(
        self,
        database: Database | None,
        chunk_count: Callable[[], int],
        ml: httpx.AsyncClient,
        toir: httpx.AsyncClient,
        external: httpx.AsyncClient,
        settings: Settings,
        *,
        prices_available: bool,
        index_error: str | None = None,
    ) -> None:
        self._database = database
        self._chunk_count = chunk_count
        self._ml = ml
        self._toir = toir
        self._external = external
        self._settings = settings
        self._prices_available = prices_available
        self._index_error = index_error

    async def checks(self) -> tuple[ReadinessCheck, ...]:
        probes = (
            _Probe("sqlite", True, self._sqlite),
            _Probe("knowledge_index", True, self._index),
            _Probe("prices", False, self._prices),
            _Probe("ollama_embeddings", False, self._ollama),
            _Probe("mock_ml", False, self._mock_ml),
            _Probe("mock_toir", False, self._mock_toir),
            _Probe("llm", False, self._llm),
        )
        if self._settings.parts_search_enabled:
            probes = (*probes, _Probe("searxng", False, self._searxng))
        return tuple(await asyncio.gather(*(_run_check(probe) for probe in probes)))

    async def _sqlite(self) -> tuple[bool, str]:
        if self._database is None:
            return False, "SQLite не готова к работе."
        await asyncio.to_thread(self._database.check_connection)
        return True, "SQLite отвечает."

    async def _index(self) -> tuple[bool, str]:
        if self._index_error is not None:
            return False, self._index_error
        count = self._chunk_count()
        return count > 0, f"Чанков загружено: {count}."

    async def _prices(self) -> tuple[bool, str]:
        if self._prices_available:
            return True, "Индекс цен ЕИС загружен."
        return False, "Цены ЕИС недоступны"

    async def _ollama(self) -> tuple[bool, str]:
        url = self._settings.embed_base_url.rstrip("/") + "/api/tags"
        response = await self._external.get(url)
        if not response.is_success:
            return False, f"HTTP {response.status_code}."
        data = response.json()
        expected = _model_tag(self._settings.embed_model)
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            return False, "Ollama вернул некорректный список моделей."
        for model in models:
            name = (
                model.get("model") or model.get("name")
                if isinstance(model, dict)
                else None
            )
            if isinstance(name, str) and _model_tag(name) == expected:
                return True, "Модель эмбеддингов доступна."
        return False, "Модель эмбеддингов отсутствует в Ollama."

    async def _mock_ml(self) -> tuple[bool, str]:
        return await self._health(self._ml, "/health")

    async def _mock_toir(self) -> tuple[bool, str]:
        return await self._health(self._toir, "/health")

    async def _llm(self) -> tuple[bool, str]:
        url = httpx.URL(self._settings.llm_base_url).copy_with(
            username=None, password=None, query=None, fragment=None
        )
        async with self._external.stream("HEAD", url) as response:
            # Сервис может требовать авторизацию или не иметь маршрута для HEAD.
            return response.status_code < 500, f"HTTP {response.status_code}."

    async def _searxng(self) -> tuple[bool, str]:
        url = self._settings.searxng_url
        if url is None:
            return False, "Адрес SearXNG не задан."
        return await self._health(self._external, url.rstrip("/") + "/healthz")

    @staticmethod
    async def _health(client: httpx.AsyncClient, url: str) -> tuple[bool, str]:
        async with client.stream("GET", url) as response:
            return response.is_success, f"HTTP {response.status_code}."
