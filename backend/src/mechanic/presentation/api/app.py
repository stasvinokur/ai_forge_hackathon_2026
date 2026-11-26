"""Фабрика FastAPI и маршрут проверки доступности."""

from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.types import Lifespan

from mechanic.application.errors import (
    DraftConflict,
    ExternalServiceError,
    InspectionConflict,
    NotFound,
)
from mechanic.domain.rules.ticket_policy import TicketPolicyError


def _request_validation_error(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Некорректные данные запроса."}, status_code=422)


def _not_found(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=404)


def _external_error(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=502)


def _conflict(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=409)


def _ticket_policy_error(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=422)


def create_app(*, lifespan: Lifespan[FastAPI] | None = None) -> FastAPI:
    app = FastAPI(title="Цифровой механик", lifespan=lifespan)
    app.add_exception_handler(RequestValidationError, _request_validation_error)
    app.add_exception_handler(NotFound, _not_found)
    app.add_exception_handler(ExternalServiceError, _external_error)
    app.add_exception_handler(DraftConflict, _conflict)
    app.add_exception_handler(InspectionConflict, _conflict)
    app.add_exception_handler(TicketPolicyError, _ticket_policy_error)

    @app.get("/api/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
