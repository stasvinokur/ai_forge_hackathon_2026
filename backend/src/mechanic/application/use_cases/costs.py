"""Расчёт затрат на выбранные детали и сводной закупки."""

from collections.abc import Iterable
from math import fsum
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from mechanic.application.errors import PricesUnavailable
from mechanic.application.ports import (
    FleetPriceStore,
    MechanicStore,
    PriceBenchmarkPort,
    VehicleRepo,
)
from mechanic.application.records import StoredDraft
from mechanic.application.use_cases.delay_costs import DelayCostService, TicketDelayCost
from mechanic.domain.models import TicketState
from mechanic.domain.parts import KitPart, PartsKits
from mechanic.domain.prices import (
    FleetPrice,
    FleetPriceInput,
    FleetPriceSource,
    normalize_designation,
)
from mechanic.domain.rules.price_benchmark import (
    EIS_MEDIAN_METHOD,
    BenchmarkStatus,
    ContractPrice,
    LaborRate,
    PriceBenchmark,
)

type PriceSource = Literal["fleet", "eis", "eis_analog", "eis_reference", "none"]


class PartPrice(
    BaseModel, frozen=True, json_schema_serialization_defaults_required=True
):
    source: PriceSource
    unit_price: float | None
    unit: str | None
    status: BenchmarkStatus | Literal["saved"]
    n: int = 0
    v_percent: float | None = None
    min: float | None = None
    max: float | None = None
    reason: str | None = None
    contracts: tuple[ContractPrice, ...] = ()
    fleet_price: FleetPrice | None = Field(default=None, exclude=True)

    @computed_field
    @property
    def fleet_source(self) -> FleetPriceSource | None:
        return self.fleet_price.source if self.fleet_price else None

    @computed_field
    @property
    def source_url(self) -> str | None:
        return self.fleet_price.source_url if self.fleet_price else None


class CostPart(BaseModel, frozen=True):
    designation: str
    name: str
    qty: int
    price: PartPrice
    line_total: float | None


class CostTotals(BaseModel, frozen=True):
    parts_rub: float
    justified_rub: float
    reference_rub: float
    unpriced_positions: int


class CostTicket(CostTotals, frozen=True):
    draft_id: str
    ticket_id: str | None
    vehicle_id: str
    engine_model: str | None
    anomaly_type: str
    state: TicketState
    parts: tuple[CostPart, ...]
    priced_count: int
    parts_count: int
    delay_cost: TicketDelayCost | None

    @computed_field
    @property
    def parts_total(self) -> float:
        return self.parts_rub


class PurchaseLine(CostTotals, frozen=True):
    designation: str
    qty_total: int
    vehicles: tuple[str, ...]
    unit_price: float | None
    total: float | None
    source: PriceSource
    fleet_source: FleetPriceSource | None
    source_url: str | None
    name: str = Field(exclude=True)
    quantities_by_price: tuple[tuple[PartPrice, int], ...] = Field(exclude=True)


class LaborRateBenchmark(LaborRate, frozen=True):
    method: Literal["медиана цен исполненных контрактов"]


class CostsOverview(BaseModel, frozen=True):
    tickets: tuple[CostTicket, ...]
    purchase: tuple[PurchaseLine, ...]
    totals: CostTotals
    labor_rate: LaborRateBenchmark
    source_note: str


def _benchmark_price(
    benchmark: PriceBenchmark, source: PriceSource, *, reason: str | None = None
) -> PartPrice:
    return PartPrice(
        source=source,
        unit_price=round(benchmark.mean, 2)
        if source != "none" and benchmark.mean is not None
        else None,
        unit=benchmark.unit,
        status=benchmark.status,
        n=benchmark.n,
        v_percent=benchmark.v_percent,
        min=benchmark.min,
        max=benchmark.max,
        reason=reason if reason is not None else benchmark.reason,
        contracts=benchmark.contracts,
    )


def _part_totals(parts: Iterable[CostPart]) -> CostTotals:
    justified: list[float] = []
    reference: list[float] = []
    unpriced = 0
    for part in parts:
        if part.line_total is None:
            unpriced += 1
        elif part.price.source == "eis_reference":
            reference.append(part.line_total)
        else:
            justified.append(part.line_total)
    justified_rub = round(fsum(justified), 2)
    reference_rub = round(fsum(reference), 2)
    return CostTotals(
        parts_rub=round(justified_rub + reference_rub, 2),
        justified_rub=justified_rub,
        reference_rub=reference_rub,
        unpriced_positions=unpriced,
    )


def _purchase(tickets: tuple[CostTicket, ...]) -> tuple[PurchaseLine, ...]:
    grouped: dict[str, list[tuple[str, CostPart]]] = {}
    for ticket in tickets:
        for part in ticket.parts:
            grouped.setdefault(normalize_designation(part.designation), []).append(
                (ticket.vehicle_id, part)
            )

    purchase = []
    for _, lines in sorted(grouped.items()):
        first = lines[0][1]
        quantities: dict[PartPrice, int] = {}
        for _, part in lines:
            quantities[part.price] = quantities.get(part.price, 0) + part.qty
        shared_price = first.price if len(quantities) == 1 else None
        totals = _part_totals(part for _, part in lines)
        purchase.append(
            PurchaseLine(
                designation=first.designation,
                name=first.name,
                qty_total=sum(quantities.values()),
                vehicles=tuple(sorted({vehicle_id for vehicle_id, _ in lines})),
                unit_price=shared_price.unit_price if shared_price else None,
                total=totals.parts_rub
                if shared_price and shared_price.unit_price is not None
                else None,
                source=shared_price.source if shared_price else "none",
                fleet_source=shared_price.fleet_source if shared_price else None,
                source_url=shared_price.source_url if shared_price else None,
                quantities_by_price=tuple(quantities.items()),
                **totals.model_dump(),
            )
        )
    return tuple(purchase)


class CostsService:
    def __init__(
        self,
        vehicles: VehicleRepo,
        drafts: MechanicStore,
        prices: FleetPriceStore,
        benchmarks: PriceBenchmarkPort,
        parts_kits: PartsKits,
        delay_costs: DelayCostService,
    ) -> None:
        self._vehicles = vehicles
        self._drafts = drafts
        self._prices = prices
        self._benchmarks = benchmarks
        self._parts_kits = parts_kits
        self._delay_costs = delay_costs

    def require_prices(self) -> None:
        if not self._benchmarks.available:
            raise PricesUnavailable("Цены ЕИС недоступны")

    def overview(self) -> CostsOverview:
        self.require_prices()
        prices = {price.designation: price for price in self._prices.list_prices()}
        engines = {
            vehicle.vehicle_id: vehicle.engine_model
            for vehicle in self._vehicles.list_vehicles()
        }
        tickets = tuple(
            self._ticket(draft, engines.get(draft.payload.vehicle_id), prices)
            for draft in self._drafts.list_cost_drafts()
        )
        return CostsOverview(
            tickets=tickets,
            purchase=_purchase(tickets),
            totals=_part_totals(part for ticket in tickets for part in ticket.parts),
            labor_rate=LaborRateBenchmark(
                **self._benchmarks.labor_rate().model_dump(), method=EIS_MEDIAN_METHOD
            ),
            source_note=self._benchmarks.source_note,
        )

    def save_price(
        self, designation: str, price: FleetPriceInput, *, login: str
    ) -> FleetPrice:
        return self._prices.save_price(
            normalize_designation(designation), price, login=login
        )

    def delete_price(self, designation: str, *, login: str) -> None:
        self._prices.delete_price(normalize_designation(designation), login=login)

    def _ticket(
        self, draft: StoredDraft, engine: str | None, prices: dict[str, FleetPrice]
    ) -> CostTicket:
        payload = draft.payload
        saved_parts = {part.designation: part for part in draft.parts.items}
        kit = {
            normalize_designation(part.designation): part
            for part in self._parts_kits.get((engine or "", payload.anomaly_type), ())
        }
        parts: list[CostPart] = []
        for designation in dict.fromkeys(payload.spare_parts):
            key = normalize_designation(designation)
            saved = saved_parts.get(designation)
            kit_part = kit.get(key)
            details = saved or kit_part
            qty = details.qty if details else 1
            name = (saved.name if saved else None) or (
                kit_part.name if kit_part else designation
            )
            price = self._price(designation, prices.get(key), kit_part, engine)
            parts.append(
                CostPart(
                    designation=designation,
                    name=name,
                    qty=qty,
                    price=price,
                    line_total=round(price.unit_price * qty, 2)
                    if price.unit_price is not None
                    else None,
                )
            )
        totals = _part_totals(parts)
        return CostTicket(
            draft_id=draft.draft_id,
            ticket_id=draft.ticket_id,
            vehicle_id=payload.vehicle_id,
            engine_model=engine,
            anomaly_type=payload.anomaly_type,
            state=draft.state,
            parts=tuple(parts),
            priced_count=len(parts) - totals.unpriced_positions,
            parts_count=len(parts),
            delay_cost=self._delay_costs.for_ticket(
                payload.anomaly_type, engine, totals.parts_rub
            ),
            **totals.model_dump(),
        )

    def _price(
        self,
        designation: str,
        fleet_price: FleetPrice | None,
        kit_part: KitPart | None,
        engine: str | None,
    ) -> PartPrice:
        if fleet_price is not None:
            return PartPrice(
                source="fleet",
                unit_price=fleet_price.price_rub,
                unit="шт.",
                status="saved",
                reason="Сохранённое интернет-предложение."
                if fleet_price.source == "internet"
                else None,
                fleet_price=fleet_price,
            )

        return self.eis_price(
            designation,
            category=kit_part.category if kit_part else None,
            engine=engine,
            include_repair_kits=kit_part is not None and kit_part.is_repair_kit,
        )

    def eis_price(
        self,
        designation: str,
        *,
        category: str | None,
        engine: str | None,
        include_repair_kits: bool = False,
    ) -> PartPrice:
        self.require_prices()
        prices = self._benchmarks.for_designation(
            designation, include_repair_kits=include_repair_kits
        )
        article = prices.benchmark
        if article.status == "converged":
            return _benchmark_price(article, "eis")

        analog = (
            self._benchmarks.for_analogs(category, engine)
            if category and engine
            else None
        )
        if analog is not None and analog.status == "converged":
            return _benchmark_price(analog, "eis_analog", reason="Оценка по аналогам.")

        reference = prices.reference
        if reference is not None:
            return PartPrice(
                source="eis_reference",
                unit_price=round(reference.median, 2),
                unit=reference.unit,
                status=article.status,
                n=reference.n,
                v_percent=article.v_percent,
                min=reference.min,
                max=reference.max,
                reason=article.reason,
                contracts=reference.contracts,
            )

        reason = f"ЕИС по артикулу — {article.reason}."
        evidence = article
        if analog is not None:
            reason += f" ЕИС по аналогам — {analog.reason}."
            if analog.n > article.n:
                evidence = analog
        return _benchmark_price(evidence, "none", reason=reason)
