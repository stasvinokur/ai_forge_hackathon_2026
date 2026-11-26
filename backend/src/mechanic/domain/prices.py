"""Идентификаторы деталей и цены, сохраняемые в прайсе парка."""

import re
from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    AwareDatetime,
    BaseModel,
    Field,
    TypeAdapter,
    field_validator,
)

from mechanic.domain.models import NonEmptyText

type FleetPriceSource = Literal["fleet", "internet"]
PositiveRubles = Annotated[float, Field(gt=0, allow_inf_nan=False, strict=True)]

_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−", "-"))
_PART_NUMBER = re.compile(r"(\d{2,4}[.-]\d{6,8})(?:-[А-ЯЁA-Z0-9]{1,3})?")
_HTTP_AUTHORITY = re.compile(r"https?://[^/?#]", re.IGNORECASE)
_HTTP_URL = TypeAdapter(AnyHttpUrl)


def normalize_designation(designation: str) -> str:
    return "".join(designation.upper().translate(_DASHES).split())


def base_designation(designation: str) -> str:
    normalized = normalize_designation(designation)
    match = _PART_NUMBER.fullmatch(normalized)
    return match[1] if match else normalized


class FleetPriceInput(BaseModel, extra="forbid", frozen=True):
    price_rub: PositiveRubles
    supplier: NonEmptyText | None = None
    source_url: Annotated[str, Field(json_schema_extra={"format": "uri"})] | None = None
    source: FleetPriceSource

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, url: str | None) -> str | None:
        if url is None:
            return None
        if _HTTP_AUTHORITY.match(url) and not any(
            char.isspace() or ord(char) < 32 or char in "\\\x7f" for char in url
        ):
            try:
                parsed = _HTTP_URL.validate_python(url)
                if (
                    parsed.port != 0
                    and parsed.username is None
                    and parsed.password is None
                ):
                    return url
            except ValueError:
                pass
        raise ValueError("Ссылка на источник должна быть адресом HTTP(S).")


class FleetPrice(FleetPriceInput, frozen=True):
    designation: str
    updated_by: str
    updated_at: AwareDatetime
