"""Оценка сопоставимых рыночных цен по наблюдениям из ЕИС."""

from collections.abc import Iterable
from datetime import date
from statistics import mean, median, quantiles, stdev
from typing import Annotated, Literal

from pydantic import BaseModel, Field

type BenchmarkStatus = Literal["converged", "not_converged", "insufficient"]

EIS_MEDIAN_METHOD = "медиана цен исполненных контрактов"
_MAX_ROWS = 200
_MIN_PRICES = 3
_MAX_PRICES = 20
_MAX_V_PERCENT = 33


class ContractPrice(BaseModel, frozen=True):
    contract_no: str
    eis_url: str
    unit_price: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    signed_at: date
    region: str
    execution: Literal["завершено", "прекращено"] = Field(exclude=True)


class PriceObservation(ContractPrice, frozen=True):
    unit: str
    line: str


class PriceBenchmark(BaseModel, frozen=True):
    status: BenchmarkStatus
    unit: str | None
    n: int
    mean: float | None
    v_percent: float | None
    min: float | None
    max: float | None
    contracts: tuple[ContractPrice, ...]
    reason: str | None


class PriceReference(BaseModel, frozen=True):
    median: float
    unit: str
    n: int
    min: float
    max: float
    contracts: tuple[ContractPrice, ...]


class FailureCost(BaseModel, frozen=True):
    median: float
    n: int
    min: float
    max: float
    method: Literal["медиана цен исполненных контрактов"]
    contracts: tuple[ContractPrice, ...]
    reason: str | None


class LaborRate(BaseModel, frozen=True):
    median: float | None
    n: int
    p25: float | None
    p75: float | None


class DesignationPrices(BaseModel, frozen=True):
    benchmark: PriceBenchmark
    reference: PriceReference | None = None


def _line_order(row: PriceObservation) -> tuple[tuple[int, ...], str]:
    # В ЕИС встречаются вложенные номера строк, например 1.8 и 1.162.
    parts = row.line.split(".")
    if all(part.isascii() and part.isdecimal() for part in parts):
        return tuple(map(int, parts)), ""
    return (), row.line


def _newest_first(observations: Iterable[PriceObservation]) -> list[PriceObservation]:
    return sorted(
        sorted(observations, key=_line_order),
        key=lambda row: (row.signed_at, row.contract_no),
        reverse=True,
    )


def _comparable_prices(
    rows: Iterable[PriceObservation],
) -> tuple[PriceObservation, ...]:
    by_unit: dict[str, dict[str, PriceObservation]] = {}
    for row in rows:
        by_unit.setdefault(row.unit, {}).setdefault(row.contract_no, row)

    # При равном покрытии сохраняем единицу с самым свежим наблюдением.
    unit = max(by_unit, key=lambda key: len(by_unit[key]), default=None)
    return tuple(by_unit[unit].values()) if unit is not None else ()


def _contract_prices(rows: Iterable[PriceObservation]) -> tuple[ContractPrice, ...]:
    return tuple(
        ContractPrice(
            contract_no=row.contract_no,
            eis_url=row.eis_url,
            unit_price=row.unit_price,
            signed_at=row.signed_at,
            region=row.region,
            execution=row.execution,
        )
        for row in rows
    )


def _one_price_per_contract(
    observations: Iterable[PriceObservation],
) -> tuple[PriceObservation, ...]:
    by_contract: dict[str, PriceObservation] = {}
    for row in _newest_first(observations):
        by_contract.setdefault(row.contract_no, row)
    return tuple(by_contract.values())


def failure_cost(observations: Iterable[PriceObservation]) -> FailureCost | None:
    rows = _one_price_per_contract(observations)
    if not rows:
        return None
    prices = [row.unit_price for row in rows]
    n = len(prices)
    return FailureCost(
        median=median(prices),
        n=n,
        min=min(prices),
        max=max(prices),
        method=EIS_MEDIAN_METHOD,
        contracts=_contract_prices(rows[:5]),
        reason=f"мало данных ({n})" if n < _MIN_PRICES else None,
    )


def labor_rate(observations: Iterable[PriceObservation]) -> LaborRate:
    prices = [row.unit_price for row in _one_price_per_contract(observations)]
    if not prices:
        return LaborRate(median=None, n=0, p25=None, p75=None)
    p25, p50, p75 = quantiles(prices, method="inclusive")
    return LaborRate(median=p50, n=len(prices), p25=p25, p75=p75)


def price_reference(observations: Iterable[PriceObservation]) -> PriceReference | None:
    rows = _comparable_prices(_newest_first(observations))
    if not rows:
        return None
    prices = [row.unit_price for row in rows]
    return PriceReference(
        median=median(prices),
        unit=rows[0].unit,
        n=len(rows),
        min=min(prices),
        max=max(prices),
        contracts=_contract_prices(rows),
    )


def price_benchmark(observations: Iterable[PriceObservation]) -> PriceBenchmark:
    rows = _newest_first(observations)[:_MAX_ROWS]
    candidates = _comparable_prices(rows)[:_MAX_PRICES]
    selected: list[PriceObservation] = []
    prices: list[float] = []
    average = variation = None
    status: BenchmarkStatus = "insufficient"
    count = len(candidates)
    contract_label = ("контрактов", "контракт", "контракта")[min(count, 2)]
    reason = f"{count} {contract_label}, нужно не меньше {_MIN_PRICES}"

    for row in candidates:
        selected.append(row)
        prices.append(row.unit_price)
        average = mean(prices)
        if len(prices) < _MIN_PRICES:
            continue
        variation = stdev(prices) / average * 100
        if variation <= _MAX_V_PERCENT:
            status, reason = "converged", None
            break
        status = "not_converged"
        reason = f"V = {variation:.2f} % — больше {_MAX_V_PERCENT} %"

    return PriceBenchmark(
        status=status,
        unit=candidates[0].unit if candidates else None,
        n=len(prices),
        mean=average,
        v_percent=variation,
        min=min(prices, default=None),
        max=max(prices, default=None),
        contracts=_contract_prices(selected),
        reason=reason,
    )
