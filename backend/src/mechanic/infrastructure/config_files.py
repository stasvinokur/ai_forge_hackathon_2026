"""Чтение предметных справочников YAML."""

from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, Field, StrictBool, TypeAdapter, model_validator

from mechanic.application.knowledge import FaultTerms
from mechanic.domain.models import AnomalyCode, ManualPage, NonEmptyText
from mechanic.domain.rules.applicability import Applicability, ApplicabilityMatrix
from mechanic.domain.rules.ticket_policy import UrgencyRule
from mechanic.domain.rules.triage import TriageThresholds

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[4] / "config"


class _DocumentedApplicability(BaseModel, extra="forbid"):
    applicable: StrictBool
    reason: NonEmptyText
    ref: ManualPage
    quote: NonEmptyText


class _UnknownApplicability(BaseModel, extra="forbid"):
    applicable: Literal["unknown"]
    reason: NonEmptyText


type _NormLimit = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class NormRange(BaseModel, extra="forbid", frozen=True):
    min: _NormLimit
    max: _NormLimit | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> NormRange:
        if self.max is not None and self.min > self.max:
            raise ValueError("Минимум норматива больше максимума.")
        return self


class NormTolerance(BaseModel, extra="forbid", frozen=True):
    nominal: _NormLimit
    tolerance: _NormLimit


class Norm(BaseModel, extra="forbid", frozen=True):
    parameter: NonEmptyText
    engine: NonEmptyText
    value: NormRange | NormTolerance
    unit: Literal["Н·м", "°", "кПа"]
    conditions: NonEmptyText
    ref: ManualPage
    quote: NonEmptyText


def _read_yaml(path: Path) -> object:
    with path.open(encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_applicability(config_dir: Path = DEFAULT_CONFIG_DIR) -> ApplicabilityMatrix:
    """Пропускает неизвестные пары, для которых domain возвращает None."""
    entries = TypeAdapter(
        dict[
            NonEmptyText,
            dict[AnomalyCode, _DocumentedApplicability | _UnknownApplicability],
        ]
    ).validate_python(_read_yaml(config_dir / "applicability.yaml"))
    return {
        engine: {
            code: Applicability(
                applicable=entry.applicable, reason=entry.reason, ref=entry.ref
            )
            for code, entry in row.items()
            if isinstance(entry, _DocumentedApplicability)
        }
        for engine, row in entries.items()
    }


def load_fault_terms(config_dir: Path = DEFAULT_CONFIG_DIR) -> dict[str, FaultTerms]:
    return TypeAdapter(dict[AnomalyCode, FaultTerms]).validate_python(
        _read_yaml(config_dir / "fault_terms.yaml")
    )


def load_norms(config_dir: Path = DEFAULT_CONFIG_DIR) -> tuple[Norm, ...]:
    return TypeAdapter(tuple[Norm, ...]).validate_python(
        _read_yaml(config_dir / "norms.yaml")
    )


def load_urgency(config_dir: Path = DEFAULT_CONFIG_DIR) -> dict[str, UrgencyRule]:
    return TypeAdapter(dict[AnomalyCode, UrgencyRule]).validate_python(
        _read_yaml(config_dir / "urgency.yaml")
    )


def load_triage(config_dir: Path = DEFAULT_CONFIG_DIR) -> TriageThresholds:
    return TriageThresholds.model_validate(_read_yaml(config_dir / "triage.yaml"))
