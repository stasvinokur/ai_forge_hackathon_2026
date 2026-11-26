"""Проверки HTTP middleware на границе API."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic_settings import SettingsConfigDict

from mechanic.bootstrap import build_app
from mechanic.infrastructure.settings import Settings
from mechanic.presentation.api.app import create_app


@pytest.fixture
def app() -> FastAPI:
    app = create_app()

    @app.post("/api/echo")
    async def echo(request: Request) -> dict[str, int]:
        return {"size": len(await request.body())}

    @app.get("/api/failure")
    async def failure() -> None:
        raise RuntimeError("Ошибка в тестовом маршруте.")

    return app


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        ({"Origin": "http://other.test"}, 403),
        ({"Origin": "https://testserver"}, 403),
        ({"Origin": "null"}, 403),
        ({"Origin": "http://testserver"}, 200),
        ({"Origin": "http://testserver", "Host": "TestServer:80"}, 200),
        ({"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}, 200),
        ({"Origin": "http://testserver", "Sec-Fetch-Site": "none"}, 200),
        ({"Origin": "http://testserver", "Sec-Fetch-Site": "cross-site"}, 403),
        ({"Origin": "http://testserver", "Sec-Fetch-Site": "same-site"}, 403),
        ({"Sec-Fetch-Site": "cross-site"}, 403),
        ({"Sec-Fetch-Site": "same-site"}, 403),
        ({"Sec-Fetch-Site": "same-origin"}, 200),
        ({"Sec-Fetch-Site": "none"}, 200),
        ({}, 200),
    ],
)
def test_origin(app: FastAPI, headers: dict[str, str], status: int) -> None:
    with TestClient(app) as client:
        response = client.post("/api/echo", content=b"abc", headers=headers)
        assert response.status_code == status
        assert response.headers["cache-control"] == "private, no-store"
        if status == 403:
            assert response.json() == {"detail": "Запрос с чужого сайта отклонён"}
        else:
            assert response.json() == {"size": 3}

        read = client.get("/api/health", headers=headers)
        assert read.status_code == 200
        assert read.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize("dev", [False, True])
def test_dev_proxy_and_configured_origins(
    dev: bool, tmp_path: Path, synthetic_index_dir: Path
) -> None:
    class LocalSettings(Settings):
        model_config = SettingsConfigDict(env_file=None)

    settings = LocalSettings(
        database_path=tmp_path / "origins.sqlite",
        index_dir=synthetic_index_dir,
        auth_secret=None,
        mechanic_password=None,
        chief_password=None,
        mechanic_dev_mode=dev,
        allowed_origins="https://public.test, https://other.test",
    )
    with TestClient(build_app(settings), base_url="http://127.0.0.1:8000") as client:
        for origin, status in (
            ("https://other.test", 204),
            ("https://public.test", 204),
            ("http://localhost:5173", 204 if dev else 403),
            ("http://127.0.0.1:5173", 204 if dev else 403),
        ):
            response = client.post(
                "/api/auth/logout",
                headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"},
            )
            assert response.status_code == status


def test_cache_on_server_error(app: FastAPI) -> None:
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/failure")
    assert response.status_code == 500
    assert response.headers["cache-control"] == "private, no-store"


@pytest.mark.asyncio
@pytest.mark.parametrize("declared_length", [False, True])
async def test_body_over_limit(app: FastAPI, declared_length: bool) -> None:
    chunks_read: list[int] = []

    async def chunks() -> AsyncIterator[bytes]:
        for size in (64 * 1024, 1, 1):
            chunks_read.append(size)
            yield b"x" * size

    headers = {"content-length": str(64 * 1024 + 2)} if declared_length else {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post("/api/echo", content=chunks(), headers=headers)
        at_limit = await client.post("/api/echo", content=b"x" * (64 * 1024))

    assert response.status_code == 413
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json() == {"detail": "Размер запроса превышает 64 КиБ."}
    assert chunks_read == ([] if declared_length else [64 * 1024, 1])
    assert at_limit.status_code == 200 and at_limit.json() == {"size": 64 * 1024}
