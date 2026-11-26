"""Фабрика FastAPI и маршрут проверки доступности."""

from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.types import Lifespan

from mechanic.application.errors import (
    DraftConflict,
    ExternalServiceError,
    InspectionConflict,
    MarketOfferConflict,
    MarketOfferError,
    NotFound,
    PricesUnavailable,
)
from mechanic.domain.rules.ticket_policy import TicketPolicyError
from mechanic.presentation.api.request_security import (
    API_NO_STORE,
    ApiRequestSecurity,
    is_api_path,
)


def _request_validation_error(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse({"detail": "Некорректные данные запроса."}, status_code=422)


def _not_found(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=404)


def _external_error(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=502)


def _conflict(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=409)


def _offer_conflict(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, MarketOfferConflict)
    return JSONResponse(
        {"detail": str(error), "current_price_rub": error.current_price_rub},
        status_code=409,
    )


def _prices_unavailable(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=503)


def _unprocessable(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, status_code=422)


def _server_error(request: Request, _error: Exception) -> Response:
    if is_api_path(request.scope["path"]):
        return JSONResponse(
            {"detail": "Внутренняя ошибка сервера."},
            status_code=500,
            headers={"Cache-Control": API_NO_STORE},
        )
    return PlainTextResponse("Internal Server Error", status_code=500)


def create_app(*, lifespan: Lifespan[FastAPI] | None = None) -> FastAPI:
    app = FastAPI(title="Цифровой механик", lifespan=lifespan)
    app.state.allowed_origins = frozenset[str]()
    app.add_middleware(ApiRequestSecurity)
    app.add_exception_handler(500, _server_error)
    app.add_exception_handler(RequestValidationError, _request_validation_error)
    app.add_exception_handler(NotFound, _not_found)
    app.add_exception_handler(ExternalServiceError, _external_error)
    app.add_exception_handler(DraftConflict, _conflict)
    app.add_exception_handler(InspectionConflict, _conflict)
    app.add_exception_handler(TicketPolicyError, _unprocessable)
    app.add_exception_handler(MarketOfferError, _unprocessable)
    app.add_exception_handler(MarketOfferConflict, _offer_conflict)
    app.add_exception_handler(PricesUnavailable, _prices_unavailable)

    @app.get("/api/health")
    async def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    return app
