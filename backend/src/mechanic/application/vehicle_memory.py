"""Сводка передачи смены из журнала диалога и заявок."""

import re
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import AwareDatetime, BaseModel

from mechanic.application.ports import MechanicStore
from mechanic.application.records import TicketHistoryEntry, answer_text
from mechanic.domain.models import TicketState, Vehicle
from mechanic.domain.rules.answer_status import AnswerStatus
from mechanic.domain.rules.injection import SanitizedText, sanitize_external_text
from mechanic.domain.rules.numbers import extract_quantities

RESUME_EXCHANGES = 3
DEFAULT_MEMORY_EXCHANGES = 8
DEFAULT_MEMORY_MAX_CHARS = 3000

_OPEN_STATES = {TicketState.DRAFT, TicketState.APPROVED, TicketState.SENDING}
_SHIFT_TIME_ZONE = ZoneInfo("Europe/Moscow")
_RESUME_QUESTION = re.compile(
    r"(?:напомни(?:те)?[, ]+)?(?:"
    r"на (?:ч[её]м|чём именно) (?:мы |вы )?остановились(?: в прошлый раз| с этой машиной)?"
    r"|где (?:мы |вы )?(?:остановились|закончили)"
    r"|что (?:мы |вы )?обсуждали(?: в прошлый раз| по этой машине)?"
    r"|что (?:было|делали) (?:в прошлый раз|в прошлую смену)"
    r"|что осталось (?:сделать|проверить)(?: по этой машине)?"
    r"|(?:передача смены|передай(?:те)? смену)"
    r")[?.!\s]*",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])|\n+")
_STATUS = {
    "answered": "ответ дан",
    "partial": "частичный ответ",
    "conflict": "расхождение в источниках",
    "not_found": "сведения не найдены",
    "refused": "ответ недоступен",
    "error": "ход завершился без ответа",
}
_TICKET_STATE = {
    TicketState.DRAFT: "черновик",
    TicketState.APPROVED: "подтверждён",
    TicketState.SENDING: "отправляется",
    TicketState.CREATED: "создана",
    TicketState.FAILED: "не отправлен",
    TicketState.UNKNOWN: "Требуется сверка с ТОиР",
}


class ResumeExchange(BaseModel, frozen=True):
    id: int
    created_at: AwareDatetime
    login: str
    session_id: str | None
    anomaly_type: str | None
    anomaly_title: str | None
    question: str
    status: AnswerStatus | Literal["error"]
    summary: str
    draft_id: str | None
    ticket_id: str | None
    inspection_confirmed: bool


class VehicleResume(BaseModel, frozen=True):
    exchanges: tuple[ResumeExchange, ...]
    open_drafts: tuple[TicketHistoryEntry, ...]
    tickets: tuple[TicketHistoryEntry, ...]
    pending_reconciliation: tuple[TicketHistoryEntry, ...] = ()


def is_resume_question(question: str) -> bool:
    return _RESUME_QUESTION.fullmatch(question.strip()) is not None


def _short_text(text: str, limit: int, *, sentences: int | None = None) -> str:
    clean = sanitize_external_text(text).text.strip()
    if sentences is not None:
        clean = " ".join(_SENTENCE.split(clean, maxsplit=sentences)[:sentences])
    clean = " ".join(clean.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def vehicle_resume(store: MechanicStore, vehicle: Vehicle, limit: int) -> VehicleResume:
    turns = store.list_recent_exchanges(vehicle.vehicle_id, limit)
    activity = store.list_ticket_history(vehicle.vehicle_id)[::-1]
    checks = {check.session_id: check for check in vehicle.sessions}
    by_draft = {item.draft_id: item for item in activity}
    exchanges = []
    for turn in turns:
        main_sections = {
            key: turn.sections[key]
            for key in ("observations", "answer", "limitations", "hypotheses", "checks", "repair")
            if key in turn.sections
        }
        summary = _short_text(answer_text(main_sections), 270, sentences=2)
        draft = by_draft.get(turn.draft_id or "")
        check = checks.get(turn.session_id or "")
        exchanges.append(
            ResumeExchange(
                id=turn.id,
                created_at=turn.created_at,
                login=_short_text(turn.login, 80),
                session_id=turn.session_id,
                anomaly_type=check.anomaly_type if check else None,
                anomaly_title=_short_text(check.anomaly_title, 100)
                if check and check.anomaly_title
                else None,
                question=_short_text(turn.question, 230),
                status=turn.status,
                summary=summary,
                draft_id=draft.draft_id if draft else None,
                ticket_id=draft.ticket_id if draft else None,
                inspection_confirmed=turn.inspection_confirmed,
            )
        )
    return VehicleResume(
        exchanges=tuple(exchanges),
        open_drafts=tuple(item for item in activity if item.state in _OPEN_STATES),
        tickets=tuple(item for item in activity if item.state == TicketState.CREATED),
        pending_reconciliation=tuple(item for item in activity if item.state == TicketState.UNKNOWN),
    )


def _check(session_id: str | None, code: str | None) -> str:
    if session_id is None:
        return "без выбранной проверки"
    return f"проверка {session_id}" + (f" ({code})" if code else "")


def _when(date: datetime) -> str:
    return date.astimezone(_SHIFT_TIME_ZONE).strftime("%d.%m.%Y %H:%M МСК")


def _without_quantities(text: str) -> str:
    for match in sorted(extract_quantities(text), key=lambda item: item.start, reverse=True):
        text = text[: match.start] + "…" + text[match.end :]
    return text


def _exchange_line(exchange: ResumeExchange, *, no_quantities: bool = False) -> str:
    question = exchange.question
    summary = exchange.summary
    if no_quantities:
        question = _without_quantities(question)
        summary = _without_quantities(summary)
    question_line = f" Вопрос «{question}»." if question else ""
    summary_line = f" Итог «{summary}»." if summary else ""
    draft = f" Черновик {exchange.draft_id}." if exchange.draft_id else ""
    ticket = f" Заявка ТОиР {exchange.ticket_id}." if exchange.ticket_id else ""
    inspection = (
        " Дефект подтверждён осмотром."
        if exchange.inspection_confirmed
        else ""
    )
    title = exchange.anomaly_title or ""
    if no_quantities:
        title = _without_quantities(title)
    check = _check(exchange.session_id, exchange.anomaly_type)
    if title:
        check += f" — {title}"
    return (
        f"{_when(exchange.created_at)}, механик {exchange.login}, "
        f"{check}. Статус ответа — {_STATUS[exchange.status]}."
        f"{question_line}{summary_line}{draft}{ticket}{inspection}"
    )


def _activity_line(item: TicketHistoryEntry) -> str:
    if item.ticket_id:
        identifier = f"Заявка ТОиР {item.ticket_id}"
    elif item.state == TicketState.CREATED:
        identifier = f"Заявка ТОиР по черновику {item.draft_id}"
    else:
        identifier = f"Черновик {item.draft_id}"
    author = _short_text(item.created_by, 80)
    timestamp = _when(item.created_at) + (f", {author}" if author else "")
    return (
        f"{identifier} · {_check(item.session_id, item.anomaly_type)}"
        f" · {_TICKET_STATE[item.state]} · {timestamp}."
    )


def memory_for_prompt(resume: VehicleResume, max_chars: int) -> str:
    # Ограничиваем размер уже экранированного блока, включая разделители.
    activity = (*resume.pending_reconciliation, *resume.open_drafts, *resume.tickets)
    lines = [_exchange_line(exchange) for exchange in resume.exchanges]
    lines.extend(_activity_line(item) for item in activity)
    block = ""
    included: list[str] = []
    for line in lines:
        candidate = SanitizedText("\n".join((*included, line)), False).for_prompt()
        if len(candidate) > max_chars:
            break
        included.append(line)
        block = candidate
    return block


def resume_answer(resume: VehicleResume) -> str:
    if not (resume.exchanges or resume.open_drafts or resume.tickets or resume.pending_reconciliation):
        return "Истории общения по этой машине пока нет."
    exchanges = resume.exchanges[:RESUME_EXCHANGES]
    activity = (*resume.open_drafts[:RESUME_EXCHANGES], *resume.tickets[:RESUME_EXCHANGES])
    lines = [_activity_line(item) for item in resume.pending_reconciliation]
    lines.extend(_exchange_line(exchange, no_quantities=True) for exchange in exchanges)
    mentioned = {exchange.draft_id for exchange in exchanges}
    lines.extend(_activity_line(item) for item in activity if item.draft_id not in mentioned)
    return "\n\n".join(lines)
