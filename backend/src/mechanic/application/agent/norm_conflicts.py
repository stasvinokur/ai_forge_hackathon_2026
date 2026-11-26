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
_TORQUE_QUESTION = re.compile(
    r"(?=.*\b(?:момент\w*|усили\w*|затяж\w*|затян\w*|тян\w*)\b)"
    r"(?=.*\bкоренн\w*\b)",
    re.IGNORECASE | re.DOTALL,
)


def requested_bearing_parameter(question: str) -> str | None:
    if not _TORQUE_QUESTION.search(question):
        return None
    if re.search(r"\b(?:стяжн\w*|горизонтальн\w*)\b", question, re.IGNORECASE):
        return _TIE_BOLTS
    return _MAIN_BOLTS


def matching_quote(evidence: Evidence, quote: str) -> bool:
    text = sanitize_external_text(evidence.text).text
    return " ".join(quote.split()).casefold() in " ".join(text.split()).casefold()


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
            "condition": self.norm.conditions,
        }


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
            f"{entry.norm.ref.page} | {entry.norm.conditions} |"
            for entry in entries
        ),
    ]
    parameter = entries[0].norm.parameter
    return (
        f"В руководствах расходятся значения параметра «{parameter}».\n\n"
        + "\n".join(rows)
        + "\n\nПеред работой согласуйте с главным механиком, какой раздел применим к вашей операции."
    )
