"""Публичный статус и диагностические детали для пользователей с сессией."""

import asyncio
from typing import cast

from fastapi import APIRouter, HTTPException, Request, Response

from mechanic.application.errors import AuthUnavailable
from mechanic.application.readiness import (
    ReadinessPort,
    ReadinessReport,
    ReadinessSummary,
    assess_readiness,
)
from mechanic.presentation.api.auth import Auth, SessionToken

router = APIRouter(prefix="/api")


async def require_workshop_ready(request: Request) -> None:
    if not request.app.state.workshop_ready:
        raise HTTPException(503, "Рабочие разделы стенда пока недоступны.")


async def _signed_in(token: SessionToken, auth: Auth) -> bool:
    if not token:
        return False
    try:
        async with asyncio.timeout(1):
            return await asyncio.to_thread(auth.current_user, token) is not None
    except TimeoutError, AuthUnavailable:
        # Без подтверждения сессии, в том числе при отказе SQLite, отчёт закрыт.
        return False


@router.get(
    "/ready",
    summary="Готовность стенда",
    responses={503: {"model": ReadinessReport | ReadinessSummary}},
)
async def ready(
    request: Request, response: Response, token: SessionToken, auth: Auth
) -> ReadinessReport | ReadinessSummary:
    port = cast(ReadinessPort, request.app.state.readiness)
    report, signed_in = await asyncio.gather(
        assess_readiness(port), _signed_in(token, auth)
    )
    if report.status == "not_ready":
        response.status_code = 503
    return report if signed_in else ReadinessSummary(status=report.status)
