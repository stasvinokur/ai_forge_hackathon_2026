"""Проверенные нормативы из руководств по двигателям."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from mechanic.domain.models import AnomalyCode, ManualPage, NonEmptyText

type _NormLimit = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class NormRange(BaseModel, extra="forbid", frozen=True):
    min: _NormLimit
    max: _NormLimit | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> Self:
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
    unit: Literal["Н·м", "кгс·м", "°", "кПа"]
    conditions: NonEmptyText
    ref: ManualPage
    quote: NonEmptyText
    fault_codes: frozenset[AnomalyCode] = frozenset()
    compare_across_conditions: bool = False


class ProcedureCondition(BaseModel, extra="forbid", frozen=True):
    parameter: NonEmptyText
    value: NonEmptyText
    conditions: NonEmptyText
    ref: ManualPage
