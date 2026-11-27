"""Комплекты деталей, подтверждённые руководствами."""

import re
from collections.abc import Mapping
from typing import Annotated

from pydantic import BaseModel, Field, StrictBool

from mechanic.domain.models import AnomalyCode, NonEmptyText, PdfPage

PartQuantity = Annotated[int, Field(ge=1, strict=True)]
PART_NUMBER = re.compile(
    r"(?<!\w)(?<!\w[-‐‑‒–—−./])"
    r"(?:[0-9]{2,6}[А-ЯЁA-Z]?[.\-‐‑‒–—−][0-9]{4,8}|[0-9]{4,})"
    r"(?:[-‐‑‒–—−][А-ЯЁA-Z0-9]{1,4})?(?!\w|[-‐‑‒–—−./]\w)",
    re.IGNORECASE,
)


def has_part_number_shape(designation: str) -> bool:
    return PART_NUMBER.fullmatch(designation) is not None


class PartDetails(BaseModel, frozen=True):
    designation: NonEmptyText
    name: NonEmptyText | None
    qty: PartQuantity
    doc_id: NonEmptyText
    pdf_page: PdfPage


class KitRepair(BaseModel, extra="forbid", frozen=True):
    doc_id: NonEmptyText
    pdf_page: PdfPage
    chunk_id: NonEmptyText
    quote: NonEmptyText
    operation: NonEmptyText


class KitPart(PartDetails, extra="forbid", frozen=True):
    name: NonEmptyText
    chunk_id: NonEmptyText
    eis: StrictBool
    category: NonEmptyText | None = None
    condition: NonEmptyText | None = None
    preselect: StrictBool = True
    repair: KitRepair | None = None

    @property
    def is_repair_kit(self) -> bool:
        name = self.name.casefold()
        return "ремкомплект" in name or "комплект ремонта" in name


class PartsKit(BaseModel, extra="forbid", frozen=True):
    engine: NonEmptyText
    code: AnomalyCode
    parts: Annotated[tuple[KitPart, ...], Field(min_length=1)]


type PartsKits = Mapping[tuple[str, str], tuple[KitPart, ...]]
