"""Правила руководств для вопросов о перегоне и буксировке."""

import re
from typing import Literal, NamedTuple

from mechanic.domain.models import Diagnosis, DiagnosisStatus, Evidence
from mechanic.domain.rules.injection import sanitize_external_text

_TOWING = re.compile(
    r"\b(?:(?:от|при|пере|про)?буксир\w*|на\s+(?:тросе|(?:ж[её]сткой|гибкой)\s+сцепке)|эвакуатор\w*)\b",
    re.IGNORECASE,
)
_DRIVING = re.compile(
    r"\b(?:своим\s+ходом|перегна\w*|перегон\w*|доеха\w*|дотян\w*|"
    r"продолж\w*\s+(?:ехать|движение)|"
    r"(?:выпуст\w*|выпуск\w*|вывести)\s+(?:машин\w*\s+)?(?:на\s+(?:линию|маршрут|рейс)|в\s+рейс))\b",
    re.IGNORECASE,
)
_UNDER_OWN_POWER = re.compile(r"\bсвоим\s+ходом\b", re.IGNORECASE)
_ALTERNATIVE = re.compile(r"\b(?:или|либо)\b", re.IGNORECASE)
_OVERHEATING = re.compile(r"\bперегрев\w*\b", re.IGNORECASE)
_LOW_PRESSURE = re.compile(
    r"\b(?:низк\w*|паде\w*|аварийн\w*)\s+давлени\w*\s+масл\w*\b",
    re.IGNORECASE,
)
_BENCH = re.compile(
    r"\b(?:испытани\w*|обкат\w*|работ\w*)\s+(?:двигател\w*\s+)?на\s+стенд\w*|"
    r"\bстендов\w*\s+(?:испытани\w*|обкат\w*)",
    re.IGNORECASE,
)
_OPERATION_SECTION = re.compile(
    r"\bэксплуатаци\w*|техническое обслуживание", re.IGNORECASE
)
_REPAIR_SECTION = re.compile(
    r"\b(?:ремонт\w*|сборк\w*|разборк\w*|дефектов\w*)", re.IGNORECASE
)
_PROHIBITION = (
    r"(?:запрещ\w*|запрет(?:ить|ите|или)|нельзя|недопустим\w*|"
    r"не\s+(?:допуска\w*|разреш\w*|следует|подлежит))"
)
_RELEASE_VERB = (
    r"(?:выпускать|выпустить|выпускай(?:те)?|выпусти(?:те)?|"
    r"эксплуатировать|эксплуатируй(?:те)?|(?:продолжать\s+)?ехать|продолжать\s+движение)"
)
_RELEASE_NOUN = r"(?:выпуск|эксплуатаци[яю]|движение)"
_RELEASE_PROHIBITION = re.compile(
    rf"\b(?:не\s+{_RELEASE_VERB}|"
    rf"{_PROHIBITION}\s+(?:дальнейш\w*\s+)?(?:{_RELEASE_VERB}|{_RELEASE_NOUN})|"
    rf"не\s+допускать\s+(?:выпуска|эксплуатации|движения)|"
    rf"{_RELEASE_NOUN}\s+(?:[\w-]+\s+){{0,7}}{_PROHIBITION}|"
    rf"{_RELEASE_VERB}\s+(?:[\w-]+\s+){{0,7}}{_PROHIBITION}|"
    rf"запрет\s+(?:на\s+)?(?:выпуск|эксплуатацию|эксплуатации))\b",
    re.IGNORECASE,
)
_RELEASE_CONDITION = re.compile(
    r"\b(?:если|при|до|пока|без)\s+\w+|\bс\s+(?:горящ\w*|неисправ\w*|отключ\w*|поврежд\w*)",
    re.IGNORECASE,
)
_STATEMENT = re.compile(r"(?<=[.!?;])\s+|\n(?=\s*(?:\d+[.)]|[-•])\s+)|\n{2,}")
_LIST_MARKER = re.compile(r"^(?:\d+[.)]|[-•>])\s+")
RELEASE_RECOMMENDATION = "Рекомендуем дефектовку до выпуска в рейс."


def split_statements(text: str) -> list[str]:
    return [part for part in _STATEMENT.split(text) if part.strip()]


def _rule_text(text: str) -> str:
    return (
        " ".join(_LIST_MARKER.sub("", text.strip()).split())
        .strip(' «»".!?;')
        .casefold()
    )


def unsupported_release_prohibition(text: str, sources: tuple[Evidence, ...]) -> bool:
    for statement in split_statements(text):
        claim = _rule_text(statement)
        if not _RELEASE_PROHIBITION.search(claim):
            continue
        if not _RELEASE_CONDITION.search(claim) or not any(
            item.source_mode == "operation"
            and len(item.pdf_pages) == 1
            and any(
                _rule_text(rule) == claim
                for rule in split_statements(sanitize_external_text(item.text).text)
            )
            for item in sources
        ):
            return True
    return False


def with_source_mode(item: Evidence) -> Evidence:
    section = item.section or ""
    if _BENCH.search("\n".join((section, item.context or "", item.text))):
        mode = "bench"
    elif _REPAIR_SECTION.search(section):
        mode = "repair"
    elif (
        _OPERATION_SECTION.search(section)
        or item.doc_id.endswith("_re")
        or item.designation.endswith(" РЭ")
    ):
        mode = "operation"
    else:
        mode = "repair"
    return item.model_copy(update={"source_mode": mode})


type MovementMode = Literal["driving", "towing"]


class OperationRule(NamedTuple):
    doc_id: str
    pages: tuple[int, ...]
    quote: str
    mode: MovementMode = "driving"
    answers_operation: bool = True


_YAMZ236_TOWING = OperationRule(
    "yamz236_re",
    (65, 134),
    "Буксировка автомобиля на расстояние свыше 20 км без отсоединения карданного вала "
    "или выжима сцепления с включенной прямой передачей не допускается.",
    mode="towing",
)
_OIL_PRESSURE = {
    "ЯМЗ-536": OperationRule(
        "yamz536_re",
        (158,),
        "Система управления двигателем включает сигнал аварийного давления масла при "
        "давлении в системе смазки 60-80 кПа (0,61 - 0,81 кгс/см²).",
        answers_operation=False,
    ),
}
_ZMZ409_OIL_PRESSURE = OperationRule(
    "zmz409_rk",
    (91,),
    "Не допускается эксплуатация двигателя с горящим сигнализатором аварийного давления масла. "
    "Это приведет к задиру подшипников коленчатого вала, распределительных валов и выходу из строя "
    "газораспределительного механизма. Загорание сигнализатора допускается при работе двигателя "
    "на минимальной частоте вращения в режиме холостого хода и при резком торможении.",
)
_ZMZ409_OVERHEATING = OperationRule(
    "zmz409_rk",
    (91,),
    "При загорании сигнализатора перегрева охлаждающей жидкости следует немедленно остановить "
    "двигатель, выявить и устранить причину перегрева.",
)
_ZMZ409_ENGINES = frozenset({"ЗМЗ-40904.10", "ЗМЗ-40905.10"})


def asks_about_operation(question: str) -> bool:
    return bool(
        _TOWING.search(question)
        or _DRIVING.search(question)
        or (
            _OVERHEATING.search(question)
            and re.search(r"\bглуш\w*\b", question, re.IGNORECASE)
        )
    )


def movement_modes(question: str) -> tuple[MovementMode, ...]:
    towing = _TOWING.search(question)
    if towing is None:
        return ("driving",)
    if _UNDER_OWN_POWER.search(question) or any(
        _DRIVING.search(part) and not _TOWING.search(part)
        for part in _ALTERNATIVE.split(question)
    ):
        return ("driving", "towing")
    return ("towing",)


def operation_rules(
    engine: str, question: str, diagnosis: Diagnosis | None
) -> tuple[OperationRule, ...]:
    modes = movement_modes(question)
    code = (
        diagnosis.anomaly_type
        if diagnosis is not None and diagnosis.status == DiagnosisStatus.ANOMALY
        else None
    )
    rules = []
    if "driving" in modes:
        if engine in _ZMZ409_ENGINES and (
            _OVERHEATING.search(question) or code == "F03"
        ):
            rules.append(_ZMZ409_OVERHEATING)
        if _LOW_PRESSURE.search(question) or code == "F02":
            if engine in _ZMZ409_ENGINES:
                rules.append(_ZMZ409_OIL_PRESSURE)
            elif engine in _OIL_PRESSURE:
                rules.append(_OIL_PRESSURE[engine])
    if engine == "ЯМЗ-236М2" and "towing" in modes:
        rules.append(_YAMZ236_TOWING)
    return tuple(rules)
