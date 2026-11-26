"""Сравнение стоимости деталей заявки и узла при отказе."""

from collections.abc import Mapping

from pydantic import BaseModel

from mechanic.application.ports import PriceBenchmarkPort
from mechanic.domain.delay_cost import DelayCostByEngine, DelayCostRule
from mechanic.domain.models import AnomalyCode
from mechanic.domain.rules.price_benchmark import FailureCost, LaborRate


class TicketDelayCost(BaseModel, frozen=True):
    code: AnomalyCode
    failed_node: str
    basis: str
    failure: FailureCost | None
    planned_parts_rub: float
    labor_rate: LaborRate
    note: str


class FleetDelayCost(BaseModel, frozen=True):
    failed_node: str
    failure_median: float
    n: int


class DelayCostService:
    def __init__(
        self,
        rules: Mapping[str, DelayCostRule | DelayCostByEngine],
        benchmarks: PriceBenchmarkPort,
    ) -> None:
        self._rules = rules
        self._benchmarks = benchmarks

    def _rule(self, code: str, engine: str | None) -> DelayCostRule | None:
        rule = self._rules.get(code)
        return rule.get(engine or "") if isinstance(rule, dict) else rule

    def for_ticket(
        self, code: str, engine: str | None, planned_parts_rub: float
    ) -> TicketDelayCost | None:
        rule = self._rule(code, engine)
        if rule is None:
            return None
        return TicketDelayCost(
            code=code,
            failed_node=rule.failed_node,
            basis=rule.basis,
            failure=self._benchmarks.failure_cost(rule.index_category, engine)
            if engine is not None
            else None,
            planned_parts_rub=planned_parts_rub,
            labor_rate=self._benchmarks.labor_rate(),
            note="Наблюдение по ценам госконтрактов, не прогноз",
        )

    def for_fleet(self, code: str, engine: str) -> FleetDelayCost | None:
        rule = self._rule(code, engine)
        if rule is None:
            return None
        failure = self._benchmarks.failure_cost(rule.index_category, engine)
        if failure is None:
            return None
        return FleetDelayCost(
            failed_node=rule.failed_node, failure_median=failure.median, n=failure.n
        )
