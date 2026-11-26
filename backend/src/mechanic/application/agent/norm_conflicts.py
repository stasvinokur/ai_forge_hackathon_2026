"""Сопоставление нормативов по параметру и условиям измерения."""

import re
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import NamedTuple

from pydantic import JsonValue

from mechanic.domain.models import Evidence
from mechanic.domain.norms import Norm, NormRange
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.numbers import extract_quantities
from mechanic.domain.rules.verifier import source_quantities

_MAIN_BOLTS = "момент затяжки болтов крышек коренных подшипников"
_TIE_BOLTS = "момент затяжки стяжных болтов крышек коренных подшипников"
_FASTENER = r"(?:(?P<tie>стяжн\w*|горизонтальн\w*)\s+|вертикальн\w*\s+)?(?:болт\w*\s+)?"
_BEARING_CAP = (
    r"(?:крыш(?:к\w*|ек)\s+коренн\w*\s+(?:подшипник\w*|опор\w*)"
    r"|коренн\w*\s+крыш(?:к\w*|ек)(?:\s+колен\w*)?)"
)
_TORQUE = r"(?:момент\w*|усили\w*|затяж\w*|затян\w*|тян\w*|затяг\w*)"
_TORQUE_QUESTIONS = (
    re.compile(
        rf"\b{_TORQUE}\s+(?:(?:затяж\w*|затян\w*|тян\w*|затяг\w*)\s+)?"
        rf"{_FASTENER}{_BEARING_CAP}\b",
        re.IGNORECASE,
    ),
    re.compile(
        rf"\b{_FASTENER}{_BEARING_CAP}\s+(?:(?:каки\w*|како\w*|с|чем|на|сколько)\s+){{0,4}}"
        rf"{_TORQUE}\b",
        re.IGNORECASE,
    ),
)
_BEARING_TORQUE = re.compile(
    rf"\b(?:{_TORQUE}|сколько\s+(?:при[её]м\w*|проход\w*|этап\w*))\b", re.IGNORECASE
)
_MAIN_BEARING = re.compile(
    rf"\b(?:{_BEARING_CAP}|коренн\w*\s+(?:опор\w*|подшипник\w*))\b", re.IGNORECASE
)
_TIE = re.compile(r"\b(?:стяжн\w*|горизонтальн\w*)\b", re.IGNORECASE)


def requested_bearing_parameter(question: str) -> str | None:
    matches = {
        _TIE_BOLTS if match["tie"] else _MAIN_BOLTS
        for pattern in _TORQUE_QUESTIONS
        for match in pattern.finditer(question)
    }
    if len(matches) == 1:
        return matches.pop()
    if (
        not matches
        and _MAIN_BEARING.search(question)
        and _BEARING_TORQUE.search(question)
    ):
        return _TIE_BOLTS if _TIE.search(question) else _MAIN_BOLTS
    return None


def matching_quote(evidence: Evidence, quote: str) -> bool:
    return source_quote(evidence, quote) is not None


def source_quote(evidence: Evidence, quote: str) -> str | None:
    text = sanitize_external_text(evidence.text).text
    pattern = r"\s+".join(re.escape(word) for word in quote.split())
    match = re.search(pattern, text, re.IGNORECASE)
    return match[0] if match and match[0] in evidence.text else None


class SourcedNorm(NamedTuple):
    norm: Norm
    source: Evidence

    @property
    def value(self) -> str:
        def number(amount: float) -> str:
            return format(Decimal(str(amount)).normalize(), "f").replace(".", ",")

        value = self.norm.value
        if isinstance(value, NormRange):
            minimum = number(value.min)
            return (
                f"не менее {minimum}"
                if value.max is None
                else f"{minimum}–{number(value.max)}"
            )
        return f"{number(value.nominal)}±{number(value.tolerance)}"

    def as_row(self) -> dict[str, JsonValue]:
        return {
            "value": self.value,
            "unit": self.norm.unit,
            "designation": self.source.designation,
            "pdf_page": self.norm.ref.page,
            "condition": self.condition,
        }

    @property
    def condition(self) -> str:
        return self.norm.conditions.replace(
            "не менее, чем в три приема", "не менее чем в три приёма"
        )


def sourced_norms(
    norms: Iterable[Norm], evidence: Iterable[Evidence]
) -> Iterable[SourcedNorm]:
    by_page: dict[tuple[str, int], list[Evidence]] = defaultdict(list)
    for item in evidence:
        for page in item.pdf_pages:
            by_page[item.doc_id, page].append(item)
    for norm in norms:
        for source in by_page.get((norm.ref.doc_id, norm.ref.page), ()):
            if norm.engine not in source.engines or not matching_quote(
                source, norm.quote
            ):
                continue
            if norm.compare_across_conditions and not matching_quote(
                source, norm.conditions
            ):
                continue
            entry = SourcedNorm(norm, source)
            quantities = extract_quantities(f"{entry.value} {norm.unit}")
            supported = source_quantities(source.text, source.context or "")
            if not quantities or any(
                match.quantity not in supported for match in quantities
            ):
                continue
            yield entry
            break


def norm_conflicts(
    entries: Iterable[SourcedNorm],
) -> tuple[tuple[SourcedNorm, ...], ...]:
    groups: dict[tuple[str, str, str], list[SourcedNorm]] = defaultdict(list)
    for entry in entries:
        norm = entry.norm
        conditions = "" if norm.compare_across_conditions else norm.conditions
        groups[norm.parameter, norm.unit, conditions].append(entry)
    return tuple(
        tuple(entries)
        for entries in groups.values()
        if len({entry.value for entry in entries}) > 1
    )


def conflict_text(entries: tuple[SourcedNorm, ...]) -> str:
    rows = [
        "| Значение | Документ | Страница PDF | Условие |",
        "| --- | --- | --- | --- |",
        *(
            f"| {entry.value} {entry.norm.unit} | {entry.source.designation} | "
            f"{entry.norm.ref.page} | {entry.condition} |"
            for entry in entries
        ),
    ]
    parameter = entries[0].norm.parameter
    return (
        f"В руководствах расходятся значения параметра «{parameter}».\n\n"
        + "\n".join(rows)
        + "\n\nПеред работой согласуйте с главным механиком, какой раздел применим к вашей операции."
    )
