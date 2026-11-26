"""Правила руководств для вопросов о перегоне и буксировке."""

import re
from typing import NamedTuple

from mechanic.domain.models import Diagnosis, DiagnosisStatus, Evidence

_TOWING = re.compile(r"\b(?:буксир\w*|на\s+тросе|эвакуатор\w*)\b", re.IGNORECASE)
_DRIVING = re.compile(
    r"\b(?:своим\s+ходом|перегна\w*|перегон\w*|доеха\w*|дотян\w*|"
    r"продолж\w*\s+(?:ехать|движение)|"
    r"(?:выпусти\w*|выпуска\w*|вывести)\s+(?:машин\w*\s+)?на\s+(?:линию|маршрут|рейс))\b",
    re.IGNORECASE,
)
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


class OperationRule(NamedTuple):
    doc_id: str
    pages: tuple[int, ...]
    quote: str
    advice: str


_YAMZ236_TOWING = OperationRule(
    "yamz236_re",
    (65, 134),
    "свыше 20 км без отсоединения карданного вала или выжима сцепления с включенной прямой передачей не допускается",
    "Руководство для описанной в нём коробки передач запрещает буксировку свыше 20 км "
    "без отсоединения карданного вала или выжима сцепления с включённой прямой передачей. "
    "Перед буксировкой уточните комплектацию машины.",
)
_OIL_PRESSURE = {
    "ЯМЗ-536": OperationRule(
        "yamz536_re",
        (158,),
        "Система управления двигателем включает сигнал аварийного давления масла",
        "При сигнале аварийного давления масла остановите двигатель и проверьте причину до перегона. "
        "По руководству сигнал срабатывает при 60–80 кПа.",
    ),
}
_ZMZ409_OIL_PRESSURE = OperationRule(
    "zmz409_rk",
    (91,),
    "Не допускается эксплуатация двигателя с горящим сигнализатором аварийного давления масла",
    "Руководство запрещает эксплуатацию двигателя с горящим сигнализатором аварийного давления масла. "
    "Остановите двигатель и устраните причину перед перегоном.",
)
_ZMZ409_OVERHEATING = OperationRule(
    "zmz409_rk",
    (91,),
    "следует немедленно остановить двигатель, выявить и устранить причину перегрева",
    "При загорании сигнализатора перегрева руководство требует немедленно остановить двигатель, "
    "выявить и устранить причину перегрева.",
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


def operation_rules(
    engine: str, question: str, diagnosis: Diagnosis | None
) -> tuple[OperationRule, ...]:
    towing = bool(_TOWING.search(question))
    towing_only = towing and not _DRIVING.search(question)
    code = (
        diagnosis.anomaly_type
        if diagnosis is not None and diagnosis.status == DiagnosisStatus.ANOMALY
        else None
    )
    rules = []
    if not towing_only:
        if engine in _ZMZ409_ENGINES and (
            _OVERHEATING.search(question) or code == "F03"
        ):
            rules.append(_ZMZ409_OVERHEATING)
        if _LOW_PRESSURE.search(question) or code == "F02":
            if engine in _ZMZ409_ENGINES:
                rules.append(_ZMZ409_OIL_PRESSURE)
            elif engine in _OIL_PRESSURE:
                rules.append(_OIL_PRESSURE[engine])
    if engine == "ЯМЗ-236М2" and towing:
        rules.append(_YAMZ236_TOWING)
    return tuple(rules)
