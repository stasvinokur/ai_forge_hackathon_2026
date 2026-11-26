"""Выделение и нормализация величин из текста руководств и ответов."""

import re
from decimal import Decimal
from typing import NamedTuple

_UNIT_ALIASES = {
    "Н·м": r"[нn]\s*[·⋅∙*×.]?\s*[мm]",
    "кгс·м": r"кгс\s*[·⋅∙*×.]?\s*м",
    "кгс·см": r"кгс\s*[·⋅∙*×.]?\s*см",
    "кгс/см²": r"кгс\s*/\s*см\s*(?:²|\^?2)",
    "об/мин": r"об\.?\s*/\s*мин|мин\s*(?:⁻¹|\^?[-−]1)|rpm",
    "л/мин": r"л\s*/\s*мин",
    "л/100 км": r"л\s*/\s*100\s*км",
    "км/ч": r"км\s*/\s*ч",
    "м/с": r"м\s*/\s*с",
    "мм²": r"мм\s*(?:²|\^?2)",
    "см²": r"см\s*(?:²|\^?2)",
    "м²": r"м\s*(?:²|\^?2)",
    "см³": r"см\s*(?:³|\^?3)",
    "м³": r"м\s*(?:³|\^?3)",
    "°C": r"°\s*[сc]",
    "°F": r"°\s*f",
}
_SIMPLE_UNITS = (
    "МПа",
    "кПа",
    "Па",
    "бар",
    "атм",
    "мм рт. ст.",
    "мм",
    "см",
    "дм",
    "км",
    "м",
    "мкм",
    "мл",
    "л",
    "кг",
    "мг",
    "г",
    "кН",
    "Н",
    "кгс",
    "кВт",
    "Вт",
    "л.с.",
    "мВ",
    "В",
    "мА",
    "А",
    "кОм",
    "Ом",
    "Гц",
    "мс",
    "мин",
    "ч",
    "с",
    "%",
    "°",
)
_UNIT_PATTERN = "|".join(
    f"(?P<unit_{index}>{pattern})"
    for index, pattern in enumerate(
        (*_UNIT_ALIASES.values(), *map(re.escape, _SIMPLE_UNITS))
    )
)
_CANONICAL_UNITS = (*_UNIT_ALIASES, *_SIMPLE_UNITS)
_DECIMAL = r"[+\-−]?(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)(?:[.,][0-9]+)?"
_QUANTITY = re.compile(
    rf"(?<![\w.,])(?P<prefix>±\s*)?(?P<first>{_DECIMAL})"
    rf"(?:\s*(?P<operator>\.\.\.|…|[‐‑‒–—−-]|±|\bдо\b)\s*(?P<second>{_DECIMAL}))?"
    rf"\s*\*{{0,2}}\s*(?:{_UNIT_PATTERN})(?!\w|\s*/)",
    re.IGNORECASE,
)


class Quantity(NamedTuple):
    unit: str
    first: Decimal
    operator: str = ""
    second: Decimal | None = None


class NumberMatch(NamedTuple):
    text: str
    start: int
    end: int
    quantity: Quantity


def _to_decimal(value: str) -> Decimal:
    return Decimal("".join(value.split()).replace(",", ".").replace("−", "-"))


def extract_quantities(text: str) -> tuple[NumberMatch, ...]:
    matches = []
    for match in _QUANTITY.finditer(text):
        unit = next(
            unit
            for index, unit in enumerate(_CANONICAL_UNITS)
            if match.group(f"unit_{index}") is not None
        )
        first = _to_decimal(match["first"])
        second = match["second"]
        if second is None:
            quantity = Quantity(unit, first, "±" if match["prefix"] else "")
        else:
            operator = "±" if match["operator"] == "±" else "-"
            quantity = Quantity(unit, first, operator, _to_decimal(second))
        matches.append(NumberMatch(match[0], match.start(), match.end(), quantity))
    return tuple(matches)
