"""Фабрика FastAPI и маршрут проверки доступности."""

from typing import Literal

from fastapi import FastAPI
from starlette.types import Lifespan


def create_app(*, lifespan: Lifespan[FastAPI] | None = None) -> FastAPI:
    app = FastAPI(title="Цифровой механик", lifespan=lifespan)

    @app.get("/api/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
