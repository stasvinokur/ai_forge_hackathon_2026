"""Фабрика FastAPI и маршрут проверки доступности."""

from typing import Literal

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Цифровой механик")

    @app.get("/api/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
