"""События хода для сценария чата и SSE."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue

from mechanic.domain.models import Diagnosis, Evidence, Verdict


@dataclass(frozen=True, slots=True)
class CheckContext:
    diagnosis: Diagnosis
    verdict: Verdict
    injection_detected: bool


@dataclass(frozen=True, slots=True)
class AgentEvent:
    """Схема событий SSE. `event` — имя SSE, `data` — объект JSON.

    tool_started: {tool}. Выдаётся перед вызовом инструмента.
    verdict: {vehicle_id, session_id, status, anomaly_type, anomaly_title,
        anomaly_score, confidence, signal_quality, color, reasons, references,
        inspection_confirmed}.
        references содержит ссылки вида {doc_id, page} из правил применимости.
        Выдаётся сразу после проверки, до продолжения разговора с моделью.
    injection_warning: {message}. Выдаётся следом за verdict при срабатывании щита ML.
    answer: {kind, sections, citations, refusal_reason}. sections содержит answer
        для direct либо observations, hypotheses, checks, repair, limitations для
        diagnostic. Источники показываются перед limitations. Каждый элемент
        citations содержит {designation, pdf_page, doc_id, chunk_id}; refusal_reason
        равен null либо коду причины отказа.
    ticket_draft: {draft_id, payload, state}. payload соответствует TicketRequest.
        cited_evidence хранит фрагменты для проверки заявки перед отправкой и
        остаётся внутри приложения. Сценарий чата добавляет в data ревизию и срочность.
    error: {message}. Выдаётся при ошибке внешнего сервиса или исчерпании раундов.
    done: {rounds, usage: {prompt, completion, cached_tokens, cost}}. cost — строка
        с суммой в USD либо null. Последнее событие, в том числе после error.

    Агент публикует итоговый проверенный текст.
    """

    event: Literal[
        "tool_started",
        "verdict",
        "injection_warning",
        "answer",
        "ticket_draft",
        "error",
        "done",
    ]
    data: dict[str, JsonValue]
    cited_evidence: tuple[Evidence, ...] = ()
    check: CheckContext | None = None
    error_detail: str | None = None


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
