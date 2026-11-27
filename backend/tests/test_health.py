import asyncio
from pathlib import Path
from secrets import token_urlsafe
from sqlite3 import OperationalError

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pydantic_settings import SettingsConfigDict

from mechanic import bootstrap
from mechanic.application.readiness import assess_readiness
from mechanic.bootstrap import build_app
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.rag.hybrid import HybridSearch
from mechanic.infrastructure.readiness import DependencyReadiness
from mechanic.infrastructure.settings import Settings
from mechanic.presentation.api.auth import SESSION_COOKIE


class LocalSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)


def test_health(tmp_path: Path) -> None:
    app = build_app(
        LocalSettings(
            database_path=tmp_path / "health.sqlite",
            index_dir=tmp_path / "missing-index",
            auth_secret=None,
            mechanic_password=None,
            chief_password=None,
        )
    )
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("failure", ["sqlite", "knowledge_index"])
def test_critical_dependency_missing_at_startup(
    tmp_path: Path, synthetic_index_dir: Path, caplog: pytest.LogCaptureFixture, failure: str
) -> None:
    database_path = tmp_path / "ready.sqlite"
    if failure == "sqlite":
        database_path.mkdir()
    password = token_urlsafe(32)
    settings = LocalSettings(
        database_path=database_path,
        index_dir=synthetic_index_dir if failure == "sqlite" else tmp_path / "missing-index",
        auth_secret=SecretStr(token_urlsafe(32)),
        mechanic_login="ready-test",
        mechanic_password=SecretStr(password),
        chief_password=None,
    )
    transport = httpx.MockTransport(lambda _request: httpx.Response(503))
    app = build_app(
        settings,
        ml_transport=transport,
        toir_transport=transport,
        readiness_transport=transport,
    )

    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        ready = client.get("/api/ready")
        assert ready.status_code == 503 and ready.json() == {"status": "not_ready"}
        assert client.get("/api/vehicles").status_code == 503
        if failure == "knowledge_index":
            assert client.post(
                "/api/auth/login",
                json={"login": settings.mechanic_login, "password": password},
            ).status_code == 200
            report = client.get("/api/ready")
            assert report.status_code == 503
            check = next(
                item for item in report.json()["checks"] if item["name"] == failure
            )
            detail = "Индекс руководств не найден: make manuals && make index"
            assert check["critical"] and not check["ok"] and check["detail"] == detail
            assert detail in caplog.messages


@pytest.mark.parametrize(
    ("failure", "parts_search_enabled", "status", "code"),
    [
        (None, False, "ready", 200),
        (None, True, "ready", 200),
        ("ollama_embeddings", False, "degraded", 200),
        ("mock_ml", False, "degraded", 200),
        ("mock_toir", False, "degraded", 200),
        ("llm", False, "degraded", 200),
        ("searxng", True, "degraded", 200),
        ("prices_missing_manifest", False, "degraded", 200),
        ("prices_corrupt_archive", False, "degraded", 200),
        ("knowledge_index", False, "not_ready", 503),
        ("sqlite", False, "not_ready", 503),
        ("sqlite_file", False, "not_ready", 503),
    ],
)
def test_readiness(
    tmp_path: Path,
    synthetic_index_dir: Path,
    synthetic_fleet_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str | None,
    parts_search_enabled: bool,
    status: str,
    code: int,
) -> None:
    password = token_urlsafe(32)
    hosts = {
        "embed.test": "ollama_embeddings",
        "ml.test": "mock_ml",
        "toir.test": "mock_toir",
        "llm.test": "llm",
        "searxng.test": "searxng",
    }
    calls: list[tuple[str, str, str]] = []
    broken_prices = failure in ("prices_missing_manifest", "prices_corrupt_archive")
    if broken_prices:
        prices = tmp_path / "prices"
        prices.mkdir()
        monkeypatch.setattr(bootstrap, "_PRICES_DIR", prices)
        if failure == "prices_corrupt_archive":
            (prices / "manifest.json").write_text(
                '{"schema_version": 2, "source": "ЕИС"}', encoding="utf-8"
            )
            (prices / "eis_auto_parts.jsonl.gz").write_bytes(b"invalid gzip")

    def dependency(request: httpx.Request) -> httpx.Response:
        name = hosts[request.url.host]
        calls.append((name, request.method, request.url.path))
        if name == "ollama_embeddings":
            models = [{"name": "unrelated-model"}]
            if failure != name:
                models.append({"name": "bge-m3:latest"})
            return httpx.Response(200, json={"models": models})
        if name == "llm":
            assert "authorization" not in request.headers
            assert not request.url.query and not request.url.userinfo
            if failure == name:
                raise httpx.ConnectError("llm.test", request=request)
            return httpx.Response(401)
        return httpx.Response(503 if failure == name else 200)

    transport = httpx.MockTransport(dependency)
    monkeypatch.setenv("INDEX_DIR", str(synthetic_index_dir))
    settings = LocalSettings(
        database_path=tmp_path / "ready.sqlite",
        vehicles_path=synthetic_fleet_path,
        auth_secret=SecretStr(token_urlsafe(32)),
        mechanic_login="ready-test",
        mechanic_password=SecretStr(password),
        chief_login="chief-ready-test",
        chief_password=SecretStr(password) if broken_prices else None,
        embed_base_url="http://embed.test:11434",
        embed_model="bge-m3",
        mock_ml_url="http://ml.test",
        mock_toir_url="http://toir.test",
        llm_base_url="https://llm.test/v1?probe=query",
        llm_api_key=SecretStr(token_urlsafe(32)),
        searxng_url="http://searxng.test",
        parts_search_enabled=parts_search_enabled,
    )
    app = build_app(
        settings,
        ml_transport=transport,
        toir_transport=transport,
        readiness_transport=transport,
    )
    if failure == "knowledge_index":
        monkeypatch.setattr(HybridSearch, "chunk_count", property(lambda _self: 0))
    if failure == "sqlite":

        def fail_sqlite_check(_self: Database) -> None:
            raise OperationalError("Ошибка подключения в тесте.")

        monkeypatch.setattr(Database, "check_connection", fail_sqlite_check)

    with TestClient(app) as client:
        session = None
        if failure == "sqlite_file":
            login = client.post(
                "/api/auth/login",
                json={"login": settings.mechanic_login, "password": password},
            )
            assert login.status_code == 200
            session = client.cookies[SESSION_COOKIE]
            client.cookies.clear()
            settings.database_path.unlink()
        anonymous = client.get("/api/ready")
        assert anonymous.status_code == code
        assert anonymous.json() == {"status": status}
        assert anonymous.headers["cache-control"] == "private, no-store"

        expected_calls = {
            ("ollama_embeddings", "GET", "/api/tags"),
            ("mock_ml", "GET", "/health"),
            ("mock_toir", "GET", "/health"),
            ("llm", "HEAD", "/v1"),
        }
        if parts_search_enabled:
            expected_calls.add(("searxng", "GET", "/healthz"))
        assert set(calls) == expected_calls
        assert len(calls) == len(expected_calls)

        if session is not None:
            client.cookies.set(SESSION_COOKIE, session)
            signed_in = client.get("/api/ready")
            assert signed_in.status_code == 503 and signed_in.json() == {
                "status": "not_ready"
            }
            assert not settings.database_path.exists()
            assert client.get("/api/health").json() == {"status": "ok"}
            return

        client.cookies.set(SESSION_COOKIE, token_urlsafe(32))
        assert client.get("/api/ready").json() == {"status": status}
        client.cookies.clear()
        assert (
            client.post(
                "/api/auth/login",
                json={"login": settings.mechanic_login, "password": password},
            ).status_code
            == 200
        )
        response = client.get("/api/ready")
        assert response.status_code == code
        assert response.json()["status"] == status
        checks = {check["name"]: check for check in response.json()["checks"]}
        assert set(checks) == {name for name, _, _ in expected_calls} | {
            "sqlite",
            "knowledge_index",
            "prices",
        }
        assert {name for name, check in checks.items() if not check["ok"]} == (
            {"prices"} if broken_prices else {failure} if failure else set()
        )
        assert {name for name, check in checks.items() if check["critical"]} == {
            "sqlite",
            "knowledge_index",
        }
        for check in checks.values():
            assert set(check) == {"name", "ok", "critical", "detail", "latency_ms"}
            assert check["detail"] and check["latency_ms"] >= 0
        assert "llm.test" not in response.text
        if broken_prices:
            assert checks["prices"]["detail"] == "Цены ЕИС недоступны"
            assert client.post(
                "/api/auth/login",
                json={"login": settings.chief_login, "password": password},
            ).status_code == 200
            assert client.post("/api/auth/consent", json={"accepted": True}).status_code == 200
            assert client.get("/api/vehicles").status_code == 200
            fleet = client.get("/api/fleet")
            assert fleet.status_code == 200
            assert all(row["delay_cost"] is None for row in fleet.json()["vehicles"])
            for path in (
                "/api/costs",
                "/api/costs/nmck.csv",
                "/api/parts/236-1011048-Б/offers",
            ):
                unavailable = client.get(path)
                assert unavailable.status_code == 503
                assert unavailable.json() == {"detail": "Цены ЕИС недоступны"}
            accept = client.post(
                "/api/parts/236-1011048-Б/offers/accept",
                json={"url": "https://shop.example/part", "price_rub": 100},
            )
            assert accept.status_code == 503
            assert accept.json() == {"detail": "Цены ЕИС недоступны"}


@pytest.mark.asyncio
async def test_readiness_checks_time_out_in_parallel() -> None:
    barrier = asyncio.Barrier(2)
    started_together: set[str] = set()

    async def slow_probe(request: httpx.Request) -> httpx.Response:
        await barrier.wait()
        started_together.add(request.url.path)
        await asyncio.Future[None]()
        return httpx.Response(200)

    async with (
        httpx.AsyncClient(
            base_url="http://mock.test",
            transport=httpx.MockTransport(lambda _: httpx.Response(200)),
        ) as mock,
        httpx.AsyncClient(transport=httpx.MockTransport(slow_probe)) as external,
    ):
        port = DependencyReadiness(
            None, lambda: 1, mock, mock, external, LocalSettings(), prices_available=True
        )
        report = await assess_readiness(port)

    assert started_together == {"/api/tags", "/v1"}
    assert report.status == "not_ready"
    assert {
        check.name
        for check in report.checks
        if not check.ok and check.detail == "Нет ответа за 1 с."
    } == {"ollama_embeddings", "llm"}
