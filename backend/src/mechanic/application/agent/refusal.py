"""Решения об отказе по двигателю, применимости и оценкам поиска."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from mechanic.application.knowledge import FaultTerms
from mechanic.domain.models import Evidence, ManualPage
from mechanic.domain.rules.applicability import ApplicabilityMatrix, check_applicability

FAULT_CODE = re.compile(r"(?<!\w)F(?:0[1-9]|1[0-4])(?!\w)", re.IGNORECASE)
_DASH = r"[-‐‑–—]"
_MODEL_ID = rf"(?:[a-z]{{1,6}}\s*{_DASH}?\s*)?\d+[^\W_]*(?:[.,-]\d+[^\W_]*)*"
_ENGINE_NOUN = r"(?:двигател[ьяюеями]+|мотор[ауеом]*)"
_ENGINE_MAKE = r"(?:ЯМЗ|YAMZ|ЗМЗ|ZMZ|КАМАЗ|ММЗ|УМЗ|ВАЗ|ТМЗ|CUMMINS|камминз|камминс)"
_ENGINE_MODEL = re.compile(
    rf"\b(?P<known>{_ENGINE_MAKE})(?:овск(?:ий|ого|ому|им|ом)|а|е|у|ом)?"
    rf"\s*(?:(?:модел\w*|сери\w*)\s+)?{_DASH}?\s*(?P<model>{_MODEL_ID})"
    rf"|\b{_ENGINE_NOUN}\s+(?:(?:модел\w*|сери\w*)\s+)?"
    rf"(?:(?P<make>[a-zа-яё]{{2,16}})(?:\s*{_DASH}\s*|\s+)(?P<other>{_MODEL_ID})"
    rf"|(?P<bare>[a-z]{{1,6}}{_DASH}?\d+[a-z0-9.-]*\b))",
    re.IGNORECASE,
)
_ENGINE_ALIASES = {
    "yamz": "ямз",
    "zmz": "змз",
    "камминз": "cummins",
    "камминс": "cummins",
}
_INJECTOR_CHECK = re.compile(
    r"\b(?:проверить|проверять|осмотреть|диагностировать)\s+"
    r"(?:(?:штатн\w*|топливн\w*|исправност\w*|работоспособност\w*)\s+)*форсунк\w*\b"
    r"|\b(?:исправн\w*|работа\w*|жив\w*)\s+ли\s+(?:штатн\w*\s+)?форсунк\w*\b",
    re.IGNORECASE,
)
_CARBURETOR_PART = re.compile(
    r"\b(?:карбюратор|корпус|жикл[её]р|распылител)\w*\b", re.IGNORECASE
)
_TURBO_ALIAS = re.compile(r"\bтурбин(?:а|у|ы|е|ой|ою)\b", re.IGNORECASE)
_COMPONENT_INSPECTION = re.compile(
    r"\bкак\s+(?:можно\s+)?(?:проверить|осмотреть|оценить|понять|определить)\b",
    re.IGNORECASE,
)


def _engine_key(name: str) -> str:
    return re.sub(rf"\s|{_DASH}", "", name.casefold()).replace(",", ".")


@dataclass(frozen=True, slots=True)
class Refusal:
    reason: Literal[
        "unsupported_engine",
        "different_engine",
        "inapplicable",
        "low_relevance",
        "insufficient_data",
    ]
    message: str
    reference: ManualPage | None = None


@dataclass(frozen=True, slots=True)
class ComponentAnswer:
    message: str
    reference: ManualPage


INSUFFICIENT_DATA = Refusal(
    "insufficient_data", "Данных недостаточно. Проведите осмотр и дефектовку узла."
)
LOW_RELEVANCE = Refusal(
    "low_relevance",
    "В руководстве не нашлось достаточно подходящих сведений. Проведите осмотр и дефектовку узла.",
)
OPERATION_DATA_MISSING = Refusal(
    "insufficient_data",
    "Данных недостаточно, чтобы разрешить перегон. Решение принимает главный механик.",
)


@dataclass(frozen=True, slots=True)
class RefusalPolicy:
    min_bm25_score: float | None = None
    min_cosine_similarity: float | None = None

    def check_question(
        self,
        question: str,
        engine: str,
        manuals_by_engine: Mapping[str, frozenset[str]],
        matrix: ApplicabilityMatrix,
        fault_terms: Mapping[str, FaultTerms],
    ) -> Refusal | ComponentAnswer | None:
        known_engines = {_engine_key(name) for name in manuals_by_engine}
        mentioned = set()
        for match in _ENGINE_MODEL.finditer(question):
            make = (match["known"] or match["make"] or "").casefold()
            model = match["model"] or match["other"] or match["bare"]
            mentioned.add(_engine_key(_ENGINE_ALIASES.get(make, make) + model))
        if not manuals_by_engine.get(engine) or mentioned - known_engines:
            return Refusal(
                "unsupported_engine", "В базе нет руководства для указанного двигателя."
            )
        if mentioned - {_engine_key(engine)}:
            return Refusal(
                "different_engine",
                "Выберите машину с двигателем, о котором спрашиваете.",
            )
        codes = {match[0].upper() for match in FAULT_CODE.finditer(question)}
        for code, applicability in matrix.get(engine, {}).items():
            if applicability.applicable:
                continue
            terms = fault_terms.get(code)
            if code in codes:
                return self.check_applicability(engine, code, matrix)
            if (
                code == "F08"
                and applicability.ref
                and "карбюратор" in applicability.reason.casefold()
                and _INJECTOR_CHECK.search(question)
                and not _CARBURETOR_PART.search(question)
            ):
                return ComponentAnswer(
                    "В штатной комплектации у этого двигателя карбюраторная система питания. "
                    "Отдельных форсунок впрыска у неё нет. Если речь о детали карбюратора, "
                    "уточните, какую деталь или какой симптом нужно проверить.",
                    applicability.ref,
                )
            if (terms is not None and _mentions_node(question, terms, engine)) or (
                code == "F09" and _TURBO_ALIAS.search(question)
            ):
                # Вопрос о проверке узла допускает справочный ответ о комплектации.
                # Запрос неприменимого норматива и явный код требуют отказа.
                if applicability.ref and _COMPONENT_INSPECTION.search(question):
                    return ComponentAnswer(applicability.reason, applicability.ref)
                return self.check_applicability(engine, code, matrix)
        return None

    def check_applicability(
        self, engine: str, code: str, matrix: ApplicabilityMatrix
    ) -> Refusal | None:
        applicability = check_applicability(engine, code, matrix)
        if applicability is None or applicability.applicable:
            return None
        return Refusal(
            "inapplicable",
            f"{applicability.reason} Проверьте карточку машины и комплектацию. Осмотрите узел по симптомам.",
            applicability.ref,
        )

    def accepts_search(self, evidence: Sequence[Evidence]) -> bool:
        thresholds = (
            (self.min_bm25_score, (item.bm25_score for item in evidence)),
            (self.min_cosine_similarity, (item.cosine_similarity for item in evidence)),
        )
        enabled = [(limit, scores) for limit, scores in thresholds if limit is not None]
        return bool(evidence) and (
            not enabled
            or any(
                any(score is not None and score >= limit for score in scores)
                for limit, scores in enabled
            )
        )


def _mentions_node(question: str, terms: FaultTerms, engine: str) -> bool:
    # Первый общий термин называет узел. Другие могут описывать детали разных
    # узлов, например «форсунка» есть и у дизельного, и у бензинового двигателя.
    node = terms.common[0].removeprefix("система ")
    for term in (node, *terms.by_engine.get(engine, ())):
        ending = r"(?:а|у|ом|е|ы|ов)?" if len(term) >= 6 else ""
        if re.search(
            rf"(?<!\w){re.escape(term)}{ending}(?!\w)", question, re.IGNORECASE
        ):
            return True
    return False
