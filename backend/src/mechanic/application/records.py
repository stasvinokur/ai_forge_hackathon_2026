"""Записи хранилища истории, черновиков и журнала."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, JsonValue

from mechanic.domain.models import Evidence, TicketDraft, TicketRequest, Urgency


class StoredDraft(TicketDraft, frozen=True):
    revision: int
    content_hash: str
    cited_evidence: tuple[Evidence, ...] = Field(exclude=True)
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


class StoredMessage(BaseModel, frozen=True):
    role: Literal["user", "agent"]
    text: str
    answer: dict[str, JsonValue] | None = None
    created_at: AwareDatetime


class AuditEntry(BaseModel, frozen=True):
    id: int
    ts: AwareDatetime
    login: str
    event: str
    details: dict[str, JsonValue]
