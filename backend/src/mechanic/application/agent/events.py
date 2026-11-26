"""События хода для сценария чата и SSE."""

from dataclasses import dataclass
from typing import Literal

from pydantic import JsonValue


@dataclass(frozen=True, slots=True)
class AgentEvent:
    """Схема событий SSE. `event` — имя SSE, `data` — объект JSON.

    tool_started: {tool}. Выдаётся перед вызовом инструмента.
    verdict: {vehicle_id, session_id, status, anomaly_type, anomaly_title,
        anomaly_score, confidence, signal_quality, color, reasons, references}.
        references содержит ссылки вида {doc_id, page} из правил применимости.
        Выдаётся сразу после проверки, до продолжения разговора с моделью.
    injection_warning: {message}. Выдаётся следом за verdict при срабатывании щита ML.
    answer: {kind, sections, citations, refusal_reason}. sections содержит answer
        для direct либо observations, hypotheses, checks, repair, limitations для
        diagnostic. Источники показываются перед limitations. Каждый элемент
        citations содержит {designation, pdf_page, doc_id, chunk_id}; refusal_reason
        равен null либо коду причины отказа.
    ticket_draft: {draft_id, payload, state}. payload соответствует TicketRequest.
    error: {message}. Выдаётся при ошибке внешнего сервиса или исчерпании раундов.
    done: {rounds, usage: {prompt, completion, cached_tokens, cost}}. cost — строка
        с суммой в USD либо null. Последнее событие, в том числе после error.

    Транспорт может добавлять delta на уровне транспорта. Агент публикует только
    итоговый проверенный текст.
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
