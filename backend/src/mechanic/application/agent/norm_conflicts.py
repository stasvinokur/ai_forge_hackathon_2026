"""Сопоставление нормативов и условий выполнения процедур."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from decimal import Decimal
from typing import NamedTuple

from pydantic import JsonValue

from mechanic.domain.models import Evidence
from mechanic.domain.norms import Norm, NormRange, ProcedureCondition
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
_VALVE_TIMING = re.compile(
    r"\b(?:когда|через\s+сколько|после\s+(?:его\s+)?(?:остановк\w*|глушени\w*|выключени\w*)|"
    r"заглуш(?:ил[аи]?|ить|ен[аоы]?|у)|"
    r"(?:холодн\w*|горяч\w*|прогрет\w*|остывш\w*)(?:\s+(?:двигател\w*|мотор\w*))?|"
    r"при\s+как\w*\s+(?:услови\w*|температур\w*)|"
    r"сколько\s+(?:ждать|выждать|минут\w*))\b",
    re.IGNORECASE,
)
_VALVE_CLEARANCE = re.compile(
    r"\b(?:теплов\w*\s+зазор\w*|зазор\w*\s+(?:в\s+приводе\s+)?клапан\w*|"
    r"клапанн\w*\s+механизм\w*)\b",
    re.IGNORECASE,
)
_ADJUST_VALVES = re.compile(
    r"\b(?:(?:от|под)?регулир\w*|выстав\w*)\s+"
    r"(?:(?:впускн\w*|выпускн\w*|все|эти|и)\s+){0,3}клапан(?:ы|ов|ами)\b|"
    r"\bклапан(?:ы|ов|ами)\s+(?:\w+\s+){0,2}(?:(?:от|под)?регулир\w*|выстав\w*)\b",
    re.IGNORECASE,
)
_ADJUSTMENT = re.compile(
    r"\b(?:(?:от|под)?регулир\w*|выстав\w*|проверк\w*|провер(?:ить|ять))\b",
    re.IGNORECASE,
)


def requested_procedure_parameter(question: str) -> str | None:
    clearance_procedure = (
        _VALVE_CLEARANCE.search(question) and _ADJUSTMENT.search(question)
    ) or _ADJUST_VALVES.search(question)
    if clearance_procedure and _VALVE_TIMING.search(question):
        return "условия регулировки тепловых зазоров клапанов"
    return None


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


class SourcedCondition(NamedTuple):
    condition: ProcedureCondition
    source: Evidence

    def as_row(self) -> dict[str, JsonValue]:
        return {
            "value": self.condition.value,
            "unit": "",
            "designation": self.source.designation,
            "pdf_page": self.condition.ref.page,
            "condition": self.condition.conditions,
        }


def procedure_conflict(
    conditions: Sequence[ProcedureCondition], sources: Sequence[Evidence]
) -> tuple[SourcedCondition, ...]:
    entries = []
    for condition in conditions:
        source = next(
            (
                item
                for item in sources
                if item.doc_id == condition.ref.doc_id
                and item.pdf_pages == (condition.ref.page,)
                and matching_quote(item, condition.value)
            ),
            None,
        )
        if source is None:
            return ()
        entries.append(SourcedCondition(condition, source))
    return tuple(entries) if len({entry.condition.value for entry in entries}) > 1 else ()


def sourced_norms(
    norms: Iterable[Norm], evidence: Iterable[Evidence]
) -> Iterator[SourcedNorm]:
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


def conflict_text(
    entries: tuple[SourcedNorm, ...] | tuple[SourcedCondition, ...],
    norms: Sequence[SourcedNorm] = (),
) -> str:
    first = entries[0]
    if isinstance(first, SourcedCondition):
        prefix = "РЭ и РК расходятся в условиях регулировки тепловых зазоров клапанов после остановки двигателя."
        suffix = (
            "Для регулировки выберите холодный двигатель. "
            "Указанное в РК время ожидания само по себе не подтверждает, что двигатель остыл."
        )
    else:
        prefix = f"В руководствах расходятся значения параметра «{first.norm.parameter}»."
        suffix = (
            "Сверьте маркировку двигателя и этап работ с условиями в таблице. "
            "Отложите работу, пока применимое значение не подтверждено."
        )
        if (
            first.norm.parameter == _MAIN_BOLTS
            and first.norm.engine == "ЯМЗ-236М2"
            and {entry.value for entry in entries if isinstance(entry, SourcedNorm)}
            == {"421–461", "430–470"}
            and {("yamz236_rk", 56), ("yamz236_rk", 286), ("yamz236_re", 68)} <= {
                (entry.norm.ref.doc_id, entry.norm.ref.page)
                for entry in entries if isinstance(entry, SourcedNorm)
            }
            and any(
                entry.norm.parameter == _MAIN_BOLTS
                and entry.norm.unit == "кгс·м"
                and entry.value == "43–47"
                and any(entry.source == row.source for row in entries)
                for entry in norms
            )
        ):
            suffix = (
                "Расхождение связано с пересчётом единиц. При коэффициенте ×9,81 в РК "
                "приведено 421–461 Н·м с округлением нижней границы вниз. "
                "При округлении коэффициента до ×10 в таблицах РК и РЭ получается 430–470 Н·м.\n\n"
                "Для вертикальных болтов используйте 43–47 кгс·м по руководству "
                "(РК, стр. 56 и 286, РЭ, стр. 68)."
            )
    rows = [
        "| Значение | Документ | Страница PDF | Условие |",
        "| --- | --- | --- | --- |",
        *(
            f"| {row['value']}{' ' + str(row['unit']) if row['unit'] else ''} | "
            f"{row['designation']} | {row['pdf_page']} | {row['condition']} |"
            for row in (entry.as_row() for entry in entries)
        ),
    ]
    return f"{prefix}\n\n" + "\n".join(rows) + f"\n\n{suffix}"
