"""Выделение и нормализация величин из текста руководств и ответов."""

import re
from decimal import Decimal
from typing import NamedTuple

_UNIT_ALIASES = {
    "Н·м": r"[нn]\s*[·⋅∙*×.]?\s*[мm]",
    "кгс·м": r"кгс\s*[·⋅∙*×.]?\s*м",
    "кгс·см": r"кгс\s*[·⋅∙*×.]?\s*см",
    "кгс/см²": r"кгс\s*/\s*см\s*(?:²|\^?2)",
    "об/мин": (
        r"об\.?\s*/\s*мин|мин\s*(?:⁻¹|\^?[-−]1)|rpm|"
        r"оборот(?:а|ов)?\s+в\s+минуту"
    ),
    "л/мин": r"л\s*/\s*мин",
    "л/100 км": r"л\s*/\s*100\s*км",
    "км/ч": r"км\s*/\s*ч",
    "м/с": r"м\s*/\s*с",
    "мм²": r"мм\s*(?:²|\^?2)",
    "см²": r"см\s*(?:²|\^?2)",
    "м²": r"м\s*(?:²|\^?2)",
    "см³": r"см\s*(?:³|\^?3)",
    "м³": r"м\s*(?:³|\^?3)",
    "мин": r"мин(?:ут(?:а|у|ы|е|ой|ами|ах)?)?",
    "ч": r"ч|час(?:а|ов|у|ом|ами|ах)?",
    "с": r"с|сек(?:унд(?:а|у|ы|е|ой|ами|ах)?)?",
    "°C": r"[°º]\s*[сc]",
    "°F": r"°\s*f",
    "°": r"[°º]|(?<=[0-9])[оo]",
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
    "%",
)
_UNIT_PATTERN = "|".join(
    f"(?P<unit_{index}>{pattern})"
    for index, pattern in enumerate(
        (*_UNIT_ALIASES.values(), *map(re.escape, _SIMPLE_UNITS))
    )
)
_CANONICAL_UNITS = (*_UNIT_ALIASES, *_SIMPLE_UNITS)
_DECIMAL = (
    r"[+\-−]?(?:[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+|[0-9]+)"
    r"(?:(?:\.|,[ \u00a0\u202f]*)[0-9]+)?"
)
_OPERATOR = r"\.\.\.|…|[‐‑‒–—−-]|±|\bдо\b"
_BOUNDS = {
    "не менее": ">=",
    "не ниже": ">=",
    "не меньше": ">=",
    "не более": "<=",
    "не выше": "<=",
    "не больше": "<=",
    "свыше": ">",
}
_BOUND_PATTERN = "|".join(phrase.replace(" ", r"\s+") for phrase in _BOUNDS)
_QUANTITY = re.compile(
    rf"(?<![\w.,])(?<![a-zа-яё][‐‑‒–—−-])"
    rf"(?:(?P<bound>{_BOUND_PATTERN})\s+)?\*{{0,2}}"
    rf"(?P<prefix>±\s*)?(?P<first>{_DECIMAL})"
    rf"(?:\s*(?:[°º]\s*(?=±\s*{_DECIMAL}\s*[°º]))?"
    rf"(?P<operator>{_OPERATOR})\s*(?P<second>{_DECIMAL}))?"
    rf"\s*\*{{0,2}}\s*(?:{_UNIT_PATTERN})(?!\w|\s*/)",
    re.IGNORECASE,
)
_HEADER_UNIT = "|".join((*_UNIT_ALIASES.values(), *map(re.escape, _SIMPLE_UNITS)))
_COLUMN_UNITS = re.compile(
    rf"(?:^|[,;]\s*|\(|\bрезьбовое соединение\s+)(?P<unit>{_HEADER_UNIT})"
    rf"(?:\s*\((?P<alternate>{_HEADER_UNIT})\))?\)?\s*$",
    re.IGNORECASE,
)
_TABLE_VALUE = (
    rf"(?:(?:{_BOUND_PATTERN})\s+)?(?:±\s*)?{_DECIMAL}"
    rf"(?:\s*(?:{_OPERATOR})\s*{_DECIMAL})?"
)
_TABLE_ROW = re.compile(
    rf"(?<![\w.,…+±‐‑‒–—−-])(?P<value>{_TABLE_VALUE})"
    rf"(?:\s*\((?P<alternate>{_TABLE_VALUE})\))?\s*$",
    re.IGNORECASE,
)


class Quantity(NamedTuple):
    unit: str
    first: Decimal
    operator: str = ""
    second: Decimal | None = None
    bound: str = ""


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
        bound = (
            _BOUNDS[" ".join(match["bound"].lower().split())] if match["bound"] else ""
        )
        # Открывающие звёздочки входят в совпадение лишь у выделенной границы.
        start = (
            match.start()
            if bound
            else match.start("prefix" if match["prefix"] else "first")
        )
        if second is None:
            quantity = Quantity(
                unit, first, "±" if match["prefix"] else "", bound=bound
            )
        else:
            operator = "±" if match["operator"] == "±" else "-"
            quantity = Quantity(unit, first, operator, _to_decimal(second), bound)
        matches.append(
            NumberMatch(text[start : match.end()], start, match.end(), quantity)
        )
    return tuple(matches)


def extract_table_quantities(text: str, context: str) -> set[Quantity]:
    """Читает значения в конце строки в порядке единиц из заголовка таблицы."""
    headers = {
        (header["unit"], header["alternate"])
        for line in context.splitlines()
        if (header := _COLUMN_UNITS.search(line.strip())) is not None
    }
    # Если заголовок содержит несколько разных единиц, колонки неразличимы.
    if len(headers) != 1:
        return set()
    unit, alternate_unit = headers.pop()
    quantities: set[Quantity] = set()
    for line in text.splitlines():
        row = _TABLE_ROW.search(line)
        if row is None or bool(row["alternate"]) != bool(alternate_unit):
            continue
        quantities.update(
            match.quantity for match in extract_quantities(f"{row['value']} {unit}")
        )
        if alternate_unit:
            quantities.update(
                match.quantity
                for match in extract_quantities(f"{row['alternate']} {alternate_unit}")
            )
    return quantities
