"""Рабочие маршруты поиска и принятия интернет-предложений."""

from asyncio import Lock
from typing import Annotated, cast
from weakref import WeakValueDictionary

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from mechanic.application.use_cases.market_offers import (
    MarketOffers,
    MarketOffersService,
)
from mechanic.domain.models import NonEmptyText, Role, User
from mechanic.domain.prices import FleetPrice, PositiveRubles
from mechanic.presentation.api.auth import AuthErrorResponse, require_role

router = APIRouter(
    prefix="/api/parts",
    tags=["Рыночные предложения"],
    responses={
        401: {"model": AuthErrorResponse, "description": "Требуется вход"},
        403: {
            "model": AuthErrorResponse,
            "description": "Требуется согласие или доступ",
        },
        422: {"model": AuthErrorResponse, "description": "Некорректные данные запроса"},
    },
)
ChiefUser = Annotated[User, Depends(require_role(Role.CHIEF))]
_PRICES_UNAVAILABLE = {"model": AuthErrorResponse, "description": "Цены ЕИС недоступны"}


class AcceptMarketOffer(BaseModel, extra="forbid", frozen=True):
    url: NonEmptyText
    price_rub: PositiveRubles


class MarketOfferConflictResponse(AuthErrorResponse):
    current_price_rub: float | None


def _get_service(request: Request) -> MarketOffersService:
    return cast(MarketOffersService, request.app.state.market_offers)


Service = Annotated[MarketOffersService, Depends(_get_service)]


@router.get(
    "/{designation:path}/offers",
    summary="Найти предложения по обозначению детали",
    dependencies=[Depends(require_role(Role.MECHANIC))],
    responses={503: _PRICES_UNAVAILABLE},
)
async def offers(
    designation: NonEmptyText, request: Request, service: Service
) -> MarketOffers:
    part = await run_in_threadpool(service.lookup, designation)
    locks: WeakValueDictionary[str, Lock] = request.app.state.market_offer_locks
    async with locks.setdefault(part.key, Lock()):
        return await service.offers(part)


@router.post(
    "/{designation:path}/offers/accept",
    summary="Принять цену предложения",
    responses={
        409: {
            "model": MarketOfferConflictResponse,
            "description": "Цена изменилась или предложение недоступно",
        },
        503: _PRICES_UNAVAILABLE,
    },
)
def accept_offer(
    designation: NonEmptyText,
    body: AcceptMarketOffer,
    user: ChiefUser,
    service: Service,
) -> FleetPrice:
    return service.accept(designation, body.url, body.price_rub, login=user.login)
