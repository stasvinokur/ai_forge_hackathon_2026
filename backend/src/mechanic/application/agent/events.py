"""События хода для сценария чата и SSE."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue

from mechanic.application.parts import DraftParts
from mechanic.application.records import CheckContext
from mechanic.domain.models import (
    AnomalyCode,
    DiagnosisStatus,
    Evidence,
    Probability,
    SignalQuality,
    Verdict,
)


class VerdictSnapshot(Verdict, frozen=True):
    vehicle_id: str
    session_id: str
    status: DiagnosisStatus
    anomaly_type: AnomalyCode | None
    anomaly_title: str | None
    anomaly_score: Probability | None
    confidence: Probability | None
    signal_quality: SignalQuality
    inspection_confirmed: bool

    @classmethod
    def from_check(
        cls, check: CheckContext, inspection_confirmed: bool
    ) -> VerdictSnapshot:
        diagnosis = check.diagnosis
        return cls(
            **check.verdict.model_dump(),
            vehicle_id=diagnosis.vehicle_id,
            session_id=diagnosis.session_id,
            status=diagnosis.status,
            anomaly_type=diagnosis.anomaly_type,
            anomaly_title=diagnosis.anomaly_title or None,
            anomaly_score=diagnosis.anomaly_score,
            confidence=diagnosis.confidence,
            signal_quality=diagnosis.signal_quality,
            inspection_confirmed=inspection_confirmed,
        )


@dataclass(frozen=True, slots=True)
class AgentEvent:
    """Схема событий SSE. `event` — имя SSE, `data` — объект JSON.

    tool_started: {tool}. Выдаётся перед вызовом инструмента.
    verdict: {vehicle_id, session_id, status, anomaly_type, anomaly_title,
        anomaly_score, confidence, signal_quality, color, reasons, references,
        inspection_confirmed, rerecord_recommended}.
        references содержит ссылки вида {doc_id, page} из правил применимости.
        Выдаётся сразу после проверки, до продолжения разговора с моделью.
    injection_warning: {message}. Выдаётся следом за verdict при срабатывании щита ML.
    parts_offers: {designation, offers: [{title, url, domain, snippet}]}.
        Результаты необязательного поиска в интернете.
    answer: {kind, sections, citations, refusal_reason, status, nearest}. sections содержит answer
        для direct либо observations, hypotheses, checks, repair, limitations для
        diagnostic. Источники показываются перед limitations. Каждый элемент
        citations содержит {designation, pdf_page, doc_id, chunk_id}; refusal_reason
        равен null либо коду причины отказа. При разночтении нормативов
        norms_conflict содержит строки {value, unit, designation, pdf_page, condition}.
        При not_found nearest содержит до трёх строк {designation, pdf_page, doc_id, excerpt}.
        При not_found и conflict manufacturer_contact содержит {organization, quote, citation},
        если в руководстве указан адрес для обращений. Ссылка входит в citations.
        При недоступности поиска parts_search_notice содержит сообщение для механика.
    ticket_draft: {draft_id, payload, state}. payload соответствует TicketRequest.
        cited_evidence хранит фрагменты для проверки заявки перед отправкой и
        остаётся внутри приложения. Сценарий чата добавляет в data ревизию,
        срочность, references_ui и parts_ui.
    error: {message}. Выдаётся при ошибке внешнего сервиса или исчерпании раундов.
    done: {rounds, usage: {prompt, completion, cached_tokens, cost}}. cost — строка
        с суммой в USD либо null. Последнее событие, в том числе после error.

    Агент публикует итоговый проверенный текст.
    """

    event: Literal[
        "tool_started",
        "verdict",
        "injection_warning",
        "parts_offers",
        "answer",
        "ticket_draft",
        "error",
        "done",
    ]
    data: dict[str, JsonValue]
    cited_evidence: tuple[Evidence, ...] = ()
    check: CheckContext | None = None
    error_detail: str | None = None
    removed_numbers: bool = False
    has_uncited_steps: bool = False
    draft_parts: DraftParts | None = None
    tool_call_id: str | None = None


def evidence_citations(evidence: Sequence[Evidence]) -> list[JsonValue]:
    return [
        {
            "designation": item.designation,
            "pdf_page": page,
            "doc_id": item.doc_id,
            "chunk_id": item.chunk_id,
        }
        for item in evidence
        for page in dict.fromkeys(item.pdf_pages)
    ]
