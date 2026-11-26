"""Решения об отказе по двигателю, применимости и оценкам поиска."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from mechanic.application.knowledge import FaultTerms
from mechanic.domain.models import Evidence, ManualPage
from mechanic.domain.rules.applicability import ApplicabilityMatrix, check_applicability

FAULT_CODE = re.compile(r"(?<!\w)F(?:0[1-9]|1[0-4])(?!\w)", re.IGNORECASE)
_MODEL_ID = r"\d+[\w]*(?:[.-]\d+[\w]*)*"
_ENGINE_MODEL = re.compile(
    rf"\b(?P<known>ЯМЗ|ЗМЗ|КАМАЗ|ММЗ|УМЗ|ВАЗ|ТМЗ|CUMMINS)"
    rf"(?:овск(?:ий|ого|ому|им|ом))?\s*[-‐‑–—]?\s*(?P<model>{_MODEL_ID})"
    rf"|\b(?:двигател[ьяюеями]+|мотор[ауеом]*)\s+"
    rf"(?P<make>[a-zа-яё]{{1,16}})\s*[-‐‑–—]\s*(?P<other>{_MODEL_ID})",
    re.IGNORECASE,
)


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
        known_engines = {name.casefold() for name in manuals_by_engine}
        mentioned = {
            re.sub(
                r"(?<=\d)-(?:м|го|й)$",
                "",
                f"{match['known'] or match['make']}-{match['model'] or match['other']}".casefold(),
            )
            for match in _ENGINE_MODEL.finditer(question)
        }
        if not manuals_by_engine.get(engine) or mentioned - known_engines:
            return Refusal(
                "unsupported_engine", "В базе нет руководства для указанного двигателя."
            )
        if mentioned - {engine.casefold()}:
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
            if terms is not None and _mentions_node(question, terms, engine):
                # Вопрос о проверке узла допускает справочный ответ о комплектации.
                # Запрос неприменимого норматива и явный код требуют отказа.
                if applicability.ref and re.search(
                    r"\bкак\s+(?:можно\s+)?проверить\b", question, re.IGNORECASE
                ):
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
