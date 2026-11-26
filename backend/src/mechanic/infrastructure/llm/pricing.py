"""Расчёт стоимости по опубликованным ставкам за миллион токенов."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, Field, TypeAdapter

type Price = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]


class ModelPricing(BaseModel):
    input_per_million: Price
    cached_input_per_million: Price | None = None
    output_per_million: Price
    source: str

    def cost(self, prompt: int, completion: int, cached_tokens: int) -> Decimal:
        cached_rate = self.cached_input_per_million
        if cached_rate is None:
            cached_rate = self.input_per_million
        return (
            (prompt - cached_tokens) * self.input_per_million
            + cached_tokens * cached_rate
            + completion * self.output_per_million
        ) / 1_000_000


def load_pricing(path: Path) -> dict[str, ModelPricing]:
    with path.open(encoding="utf-8") as file:
        return TypeAdapter(dict[str, ModelPricing]).validate_python(
            yaml.safe_load(file)
        )
