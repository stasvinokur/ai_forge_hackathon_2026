"""Записи хранилища истории, черновиков и журнала."""

from collections.abc import Mapping
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, field_validator

from mechanic.application.parts import DraftParts
from mechanic.domain.models import (
    Diagnosis,
    Evidence,
    TicketDraft,
    TicketRequest,
    TicketState,
    Urgency,
    Verdict,
    normalize_toir_ticket_id,
)
from mechanic.domain.rules.answer_status import AnswerStatus
from mechanic.domain.rules.injection import sanitize_external_text

TurnKind = Literal["exchange", "resume"]


def answer_text(sections: Mapping[str, JsonValue]) -> str:
    blocks = []
    for value in sections.values():
        if isinstance(value, str):
            blocks.append(value)
        elif isinstance(value, dict) and isinstance(steps := value.get("steps"), list):
            blocks.extend(
                step["text"]
                for step in steps
                if isinstance(step, dict) and isinstance(step.get("text"), str)
            )
    return "\n\n".join(blocks)


class CheckContext(BaseModel, frozen=True):
    diagnosis: Diagnosis
    verdict: Verdict
    injection_detected: bool


class StoredDraft(TicketDraft, frozen=True):
    revision: int
    content_hash: str
    cited_evidence: tuple[Evidence, ...] = Field(exclude=True)
    parts: DraftParts = Field(exclude=True)
    inspection_confirmed: bool
    recommended_urgency: Urgency
    urgency_override: Urgency | None
    created_by: str
    ticket_id: str | None = None
    message: str | None = None


class StoredTicket(BaseModel, frozen=True):
    ticket_id: str
    draft_id: str
    payload: TicketRequest
    created_by: str
    created_at: AwareDatetime


class VehicleTickets(BaseModel, frozen=True):
    ticket_ids: tuple[str, ...] = ()
    needs_toir_check: bool = False


class TicketHistoryEntry(BaseModel, frozen=True):
    draft_id: str
    ticket_id: str | None
    session_id: str
    anomaly_type: str
    state: TicketState
    created_by: str
    created_at: AwareDatetime

    @field_validator("ticket_id")
    @classmethod
    def sanitize_ticket_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        clean = sanitize_external_text(value)
        return None if clean.detected else normalize_toir_ticket_id(clean.text)


class StoredMessage(BaseModel, frozen=True):
    role: Literal["user", "agent"]
    text: str
    answer: dict[str, JsonValue] | None = None
    created_at: AwareDatetime


class StoredExchange(BaseModel, frozen=True):
    id: int
    created_at: AwareDatetime
    login: str
    session_id: str | None
    question: str
    status: AnswerStatus | Literal["error"]
    sections: dict[str, JsonValue]
    draft_id: str | None
    inspection_confirmed: bool


class PartsOffer(BaseModel, frozen=True):
    title: str
    url: str
    domain: str
    snippet: str


class PartsOffers(BaseModel, frozen=True):
    designation: str
    offers: tuple[PartsOffer, ...]


class AuditEntry(BaseModel, frozen=True):
    id: int
    ts: AwareDatetime
    login: str
    event: str
    details: dict[str, JsonValue]
