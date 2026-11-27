"""Журнал, сигналы и сводка для администратора стенда."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field

from mechanic.application.access import AccessEvent, AccessFilters, AccessVisit
from mechanic.application.admin import (
    AdminJournal,
    AdminPeriod,
    AdminSignal,
    AdminSummary,
    RequestDetail,
    RequestFilters,
    RequestItem,
    SignalResolution,
    SignalState,
)
from mechanic.domain.models import Role, User
from mechanic.presentation.api.access import AccessJournal
from mechanic.presentation.api.auth import AuthErrorResponse, require_role

_admin_only = require_role(Role.ADMIN)
AdminUser = Annotated[User, Depends(_admin_only)]
router = APIRouter(
    prefix="/api/admin",
    tags=["Администратор"],
    dependencies=[Depends(_admin_only)],
    responses={
        401: {"model": AuthErrorResponse, "description": "Требуется вход"},
        403: {
            "model": AuthErrorResponse,
            "description": "Требуется роль администратора и согласие",
        },
        422: {"model": AuthErrorResponse, "description": "Некорректные данные запроса"},
    },
)


def _journal(request: Request) -> AdminJournal:
    journal: AdminJournal | None = getattr(request.app.state, "admin_journal", None)
    if journal is None:
        raise HTTPException(503, "Журнал запросов временно недоступен.")
    return journal


Journal = Annotated[AdminJournal, Depends(_journal)]


class ResolveSignal(BaseModel, extra="forbid"):
    note: Annotated[str, Field(max_length=2000)] | None = None


@router.get("/requests", summary="Список запросов помощника")
def list_requests(
    journal: Journal, filters: Annotated[RequestFilters, Query()]
) -> tuple[RequestItem, ...]:
    return journal.list_requests(filters)


@router.get(
    "/requests/{request_id}",
    summary="Детали и трейс запроса",
    responses={404: {"model": AuthErrorResponse, "description": "Запрос не найден"}},
)
def get_request(
    journal: Journal, request_id: Annotated[int, Path(ge=1, le=2**63 - 1)]
) -> RequestDetail:
    return journal.get_request(request_id)


@router.get("/signals", summary="Сигналы по запросам")
def list_signals(
    journal: Journal,
    state: SignalState = "open",
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> tuple[AdminSignal, ...]:
    return journal.list_signals(state, offset=offset, limit=limit)


@router.post(
    "/signals/{signal_id}/resolve",
    summary="Отметить сигнал как разобранный",
    responses={404: {"model": AuthErrorResponse, "description": "Сигнал не найден"}},
)
def resolve_signal(
    signal_id: str, body: ResolveSignal, user: AdminUser, journal: Journal
) -> SignalResolution:
    note = body.note.strip() if body.note else None
    return journal.resolve(signal_id, login=user.login, note=note)


@router.get("/summary", summary="Сводка по запросам и сигналам")
def summary(journal: Journal, period: Annotated[AdminPeriod, Query()]) -> AdminSummary:
    return journal.summary(period)


@router.get("/access", summary="Лента событий посещений")
def access_events(
    journal: AccessJournal, filters: Annotated[AccessFilters, Query()]
) -> tuple[AccessEvent, ...]:
    return journal.list_events(filters)


@router.get("/access/visits", summary="Сводка визитов")
def access_visits(
    journal: AccessJournal, filters: Annotated[AccessFilters, Query()]
) -> tuple[AccessVisit, ...]:
    return journal.list_visits(filters)
