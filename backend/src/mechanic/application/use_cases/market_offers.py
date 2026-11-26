"""Поиск предложений по подтверждённым артикулам и принятие цены."""

import re
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from threading import Lock
from time import monotonic
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from mechanic.application.errors import (
    ExternalServiceError,
    MarketOfferConflict,
    MarketOfferError,
)
from mechanic.application.ports import MechanicStore, PartsSearchPort, VehicleRepo
from mechanic.application.records import PartsOffer
from mechanic.application.use_cases.costs import CostsService
from mechanic.domain.parts import PartsKits
from mechanic.domain.prices import FleetPrice, FleetPriceInput, normalize_designation
from mechanic.domain.rules.injection import sanitize_external_text

_TTL_SECONDS = 3600
_CACHE_SIZE = 256
_OFFER_LIMIT = 5
_UNAVAILABLE = "Поиск предложений сейчас недоступен"
_RUB_PRICE = re.compile(
    r"(?<![\w.,])(?P<sign>[+\-−][ \u00a0\u202f]*)?"
    r"(?P<rubles>[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)"
    r"(?:,(?P<kopeks>[0-9]{1,2}))?[ \u00a0\u202f]*"
    r"(?:₽|(?:руб(?:л(?:ей|я|и))?|р)\b\.?)",
    re.IGNORECASE,
)
_MINUS_BEFORE = re.compile(r"[-−]\s*$")
_NON_PRICE = r"\b(?:скидк\w*|экономи(?:я|и|ю|ей|ею)|выгод(?:а|ы|у|е|ой|ою)|доставк\w*)\b"
_NON_PRICE_BEFORE = re.compile(
    r"(?<!со )(?<!с )(?<!без )" + _NON_PRICE
    + r"(?:(?!\bцен[ауы]\b)[^.!?;₽\n]){0,40}$",
    re.IGNORECASE,
)
_NON_PRICE_AFTER = re.compile(
    r"^[\s,:(–—-]*(?:(?:стоимость|сумма|размер)\s+)?" + _NON_PRICE
    + r"(?!\s+бесплатн\w*)",
    re.IGNORECASE,
)


class MarketOffer(PartsOffer, frozen=True):
    price_rub: float | None


class ComparedOffer(MarketOffer, frozen=True):
    delta_percent: float | None


class EisComparison(BaseModel, frozen=True):
    basis: Literal["justified", "reference"] | None
    unit_price: float | None
    n: int
    v_percent: float | None

    def delta_percent(self, price: float | None) -> float | None:
        if self.basis != "justified" or not self.unit_price or price is None:
            return None
        delta = (price - self.unit_price) / self.unit_price * 100
        return round(delta, 2) if isfinite(delta) else None


class MarketOffers(BaseModel, frozen=True):
    designation: str
    offers: tuple[ComparedOffer, ...]
    eis: EisComparison
    cached_at: AwareDatetime | None
    notice: str | None


@dataclass(frozen=True)
class OfferQuery:
    key: str
    designation: str
    query: str
    eis: EisComparison


@dataclass(frozen=True)
class _CachedOffers:
    offers: tuple[MarketOffer, ...]
    cached_at: datetime
    expires_at: float


def _extract_price(title: str, snippet: str) -> float | None:
    for text in (title, snippet):
        matches = tuple(_RUB_PRICE.finditer(text))
        for index, match in enumerate(matches):
            before = text[matches[index - 1].end() if index else 0 : match.start()]
            following = matches[index + 1] if index + 1 < len(matches) else None
            after = text[match.end() : following.start() if following else None]
            if (
                (match["sign"] or "").startswith(("-", "−"))
                or _MINUS_BEFORE.search(before)
                or _NON_PRICE_BEFORE.search(before)
                or (
                    _NON_PRICE_AFTER.match(after)
                    and not (following and _NON_PRICE_BEFORE.search(after))
                )
            ):
                continue
            rubles = "".join(match["rubles"].split())
            amount = float(f"{rubles}.{match['kopeks'] or '0'}")
            if isfinite(amount) and amount > 0:
                return amount
    return None


def _market_offers(results: Sequence[PartsOffer]) -> tuple[MarketOffer, ...]:
    offers: dict[str, MarketOffer] = {}
    for result in results:
        if result.url in offers or not result.domain:
            continue
        try:
            FleetPriceInput.validate_source_url(result.url)
        except ValueError:
            continue
        title = sanitize_external_text(result.title).text
        snippet = sanitize_external_text(result.snippet).text
        offers[result.url] = MarketOffer(
            title=title,
            snippet=snippet,
            url=result.url,
            domain=result.domain,
            price_rub=_extract_price(title, snippet),
        )
        if len(offers) == _OFFER_LIMIT:
            break
    return tuple(offers.values())


class MarketOffersService:
    def __init__(
        self,
        vehicles: VehicleRepo,
        drafts: MechanicStore,
        parts_kits: PartsKits,
        costs: CostsService,
        search: PartsSearchPort | None,
    ) -> None:
        self._vehicles = vehicles
        self._drafts = drafts
        self._parts_kits = parts_kits
        self._costs = costs
        self._search = search
        self._cache: OrderedDict[str, _CachedOffers] = OrderedDict()
        self._cache_lock = Lock()

    async def offers(self, part: OfferQuery) -> MarketOffers:
        cached = self._cached(part.key)
        if cached is None and self._search is not None:
            cached = await self._fetch(part, self._search)
        return MarketOffers(
            designation=part.designation,
            offers=tuple(
                ComparedOffer(
                    **offer.model_dump(),
                    delta_percent=part.eis.delta_percent(offer.price_rub),
                )
                for offer in cached.offers
            )
            if cached is not None
            else (),
            eis=part.eis,
            cached_at=cached.cached_at if cached is not None else None,
            notice=_UNAVAILABLE if cached is None else None,
        )

    def accept(
        self, designation: str, url: str, price_rub: float, *, login: str
    ) -> FleetPrice:
        self._costs.require_prices()
        key = normalize_designation(designation)
        cached = self._cached(key)
        offer = (
            next((item for item in cached.offers if item.url == url), None)
            if cached
            else None
        )
        if offer is None:
            raise MarketOfferConflict(
                "Предложение не найдено. Обновите поиск по детали.", None
            )
        if offer.price_rub != price_rub:
            raise MarketOfferConflict(
                "Цена предложения изменилась. Обновите поиск по детали.", offer.price_rub
            )
        price = FleetPriceInput(
            price_rub=price_rub,
            supplier=offer.domain,
            source="internet",
            source_url=offer.url,
        )
        return self._costs.save_price(key, price, login=login)

    def lookup(self, designation: str) -> OfferQuery:
        self._costs.require_prices()
        key = normalize_designation(designation)
        drafts = self._drafts.find_part_drafts(key)
        engines = {v.vehicle_id: v.engine_model for v in self._vehicles.list_vehicles()}
        contexts = {
            (engines.get(draft.payload.vehicle_id), draft.payload.anomaly_type)
            for draft in drafts
        }
        name = None
        article = key
        for draft in drafts:
            for part in draft.parts.items:
                if normalize_designation(part.designation) == key:
                    article, name = part.designation, part.name
                    if name is not None:
                        break
            if name:
                break

        analogs = set()
        repair_kit_contexts = set()
        matching_contexts = set()
        for context, kit in self._parts_kits.items():
            engine, _ = context
            for part in kit:
                if normalize_designation(part.designation) == key:
                    if name is None:
                        article, name = part.designation, part.name
                    if not contexts or context in contexts:
                        matching_contexts.add(context)
                        if part.is_repair_kit:
                            repair_kit_contexts.add(context)
                        if part.category:
                            analogs.add((engine, part.category))
        if not drafts and name is None:
            raise MarketOfferError("Обозначение не найдено в руководствах")

        # При нескольких двигателях выбор аналога требует контекста машины.
        if len(analogs) == 1 and len({engine for engine, _ in contexts}) <= 1:
            engine, category = next(iter(analogs))
        else:
            engine, category = None, None
        price = self._costs.eis_price(
            article,
            category=category,
            engine=engine,
            include_repair_kits=bool(repair_kit_contexts)
            and (contexts or matching_contexts) == repair_kit_contexts,
        )
        basis = None
        if price.source in {"eis", "eis_analog"}:
            basis = "justified"
        elif price.source == "eis_reference":
            basis = "reference"
        eis = EisComparison(
            basis=basis,
            unit_price=price.unit_price,
            n=price.n,
            v_percent=price.v_percent,
        )
        safe_name = sanitize_external_text(name).text if name is not None else ""
        query = " ".join(filter(None, (article, safe_name, "купить")))
        return OfferQuery(key, article, query, eis)

    def _cached(self, key: str) -> _CachedOffers | None:
        with self._cache_lock:
            cached = self._cache.get(key)
            if cached is not None:
                if cached.expires_at <= monotonic():
                    del self._cache[key]
                    return None
                self._cache.move_to_end(key)
            return cached

    async def _fetch(
        self, part: OfferQuery, search: PartsSearchPort
    ) -> _CachedOffers | None:
        try:
            results = await search.search(part.query)
        except ExternalServiceError, TimeoutError:
            return None
        cached = _CachedOffers(
            _market_offers(results), datetime.now(UTC), monotonic() + _TTL_SECONDS
        )
        with self._cache_lock:
            self._cache[part.key] = cached
            if len(self._cache) > _CACHE_SIZE:
                self._cache.popitem(last=False)
        return cached
