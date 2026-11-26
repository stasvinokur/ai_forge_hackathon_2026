"""Индекс цен контрактов ЕИС, загружаемый при старте."""

import gzip
import logging
import re
import zlib
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from mechanic.domain.models import NonEmptyText
from mechanic.domain.prices import base_designation, normalize_designation
from mechanic.domain.rules.price_benchmark import (
    DesignationPrices,
    FailureCost,
    LaborRate,
    PriceBenchmark,
    PriceObservation,
    failure_cost,
    labor_rate,
    price_benchmark,
    price_reference,
)

_ENGINE_FAMILIES = {
    "ЯМЗ-236М2": "ЯМЗ-236/238",
    "ЯМЗ-536": "ЯМЗ-536",
    "ЗМЗ-5234.10": "ЗМЗ-5234",
    "ЗМЗ-40904.10": "ЗМЗ-409",
    "ЗМЗ-40905.10": "ЗМЗ-409",
}
_HOUR = re.compile(r"(?:(?:н|нормо|чел|человеко)[.\s\-‐‑‒–—·]*)?ч(?:ас(?:а|ов|ы)?)?\.?")
_GOODS_UNITS = {"шт.", "компл."}
logger = logging.getLogger(__name__)


class _Manifest(BaseModel):
    schema_version: Literal[2]
    source: NonEmptyText


class _IndexRow(PriceObservation, frozen=True):
    designation: str | None
    designation_match: Literal["exact", "base"] | None
    category: str
    engine_family: str | None
    item_kind: Literal["part", "service", "repair_kit"]


class EisPriceIndex:
    def __init__(self, directory: Path) -> None:
        self._exact: dict[str, list[_IndexRow]] = defaultdict(list)
        self._base: dict[str, list[_IndexRow]] = defaultdict(list)
        self._by_category: dict[tuple[str, str], list[_IndexRow]] = defaultdict(list)
        self._labor_rate = labor_rate(())
        self.source_note = ""
        try:
            self._load(directory)
        except (OSError, EOFError, ValueError, zlib.error) as error:
            logger.warning("Не удалось загрузить индекс ЕИС (%s).", type(error).__name__)
            self._exact.clear()
            self._base.clear()
            self._by_category.clear()
            self.available = False
        else:
            self.available = True

    def _load(self, directory: Path) -> None:
        manifest = _Manifest.model_validate_json(
            (directory / "manifest.json").read_bytes()
        )
        hours: list[_IndexRow] = []
        with gzip.open(
            directory / "eis_auto_parts.jsonl.gz", "rt", encoding="utf-8"
        ) as file:
            for line in file:
                row = _IndexRow.model_validate_json(line)
                if row.category == "нормо-час" and _HOUR.fullmatch(
                    row.unit.strip().casefold()
                ):
                    hours.append(row)
                if row.item_kind == "service" or row.unit not in _GOODS_UNITS:
                    continue
                if row.designation and row.designation_match == "exact":
                    self._exact[normalize_designation(row.designation)].append(row)
                elif row.designation and row.designation_match == "base":
                    self._base[base_designation(row.designation)].append(row)
                if row.item_kind == "part" and row.engine_family:
                    self._by_category[row.category, row.engine_family].append(row)
        self._labor_rate = labor_rate(hours)
        self.source_note = manifest.source

    def for_designation(
        self, designation: str, *, include_repair_kits: bool = False
    ) -> DesignationPrices:
        exact = tuple(
            row
            for row in self._exact.get(normalize_designation(designation), ())
            if include_repair_kits or row.item_kind == "part"
        )
        benchmark = price_benchmark(exact)
        base = (
            tuple(
                row
                for row in self._base.get(base_designation(designation), ())
                if include_repair_kits or row.item_kind == "part"
            )
            if benchmark.status == "insufficient"
            else ()
        )
        if base:
            benchmark = price_benchmark((*exact, *base))
        reference = (
            price_reference(exact or base) if benchmark.status != "converged" else None
        )
        return DesignationPrices(benchmark=benchmark, reference=reference)

    def for_analogs(self, category: str, engine_model: str) -> PriceBenchmark:
        return self._for_category(category, engine_model)

    def labor_rate(self) -> LaborRate:
        return self._labor_rate

    def engine_assembly(self, engine_model: str) -> PriceBenchmark:
        return self._for_category("двигатель в сборе", engine_model)

    def failure_cost(self, category: str, engine_model: str) -> FailureCost | None:
        return failure_cost(self._category_rows(category, engine_model))

    def _for_category(self, category: str, engine_model: str) -> PriceBenchmark:
        return price_benchmark(self._category_rows(category, engine_model))

    def _category_rows(self, category: str, engine_model: str) -> Sequence[_IndexRow]:
        family = _ENGINE_FAMILIES.get(engine_model, engine_model)
        return self._by_category.get((category, family), ())
