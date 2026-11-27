"""Модели диагностики, источников и заявок."""

import re
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator

NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
AnomalyCode = Annotated[str, StringConstraints(pattern=r"^F(0[1-9]|1[0-4])$")]
Probability = Annotated[float, Field(ge=0, le=1)]
PdfPage = Annotated[int, Field(ge=1, strict=True)]
_TOIR_TICKET_ID = re.compile(r"TKT-[0-9]{4,}", re.IGNORECASE | re.ASCII)


def normalize_toir_ticket_id(value: str) -> str | None:
    value = value.strip()
    return value.upper() if _TOIR_TICKET_ID.fullmatch(value) else None


class DiagnosisStatus(StrEnum):
    NORMAL = "normal"
    ANOMALY = "anomaly"
    CHECK_FAILED = "check_failed"


class SignalQuality(StrEnum):
    GOOD = "good"
    WARNING = "warning"
    BAD = "bad"


class Diagnosis(BaseModel, frozen=True):
    vehicle_id: NonEmptyText
    session_id: NonEmptyText
    status: DiagnosisStatus
    anomaly_type: AnomalyCode | None
    anomaly_title: str | None
    anomaly_score: Probability | None
    confidence: Probability | None
    signal_quality: SignalQuality
    description: str
    model_version: NonEmptyText


class DiagnosticSession(Diagnosis, frozen=True):
    checked_at: AwareDatetime


class Vehicle(BaseModel, frozen=True):
    vehicle_id: NonEmptyText
    garage_no: NonEmptyText
    make: NonEmptyText
    model: str | None
    vehicle_type: NonEmptyText
    engine_model: NonEmptyText
    fuel: NonEmptyText
    sessions: tuple[DiagnosticSession, ...] = ()


class Reference(BaseModel, extra="forbid", frozen=True):
    manual: NonEmptyText
    pdf_page: PdfPage


class ManualPage(BaseModel, frozen=True):
    doc_id: NonEmptyText
    page: PdfPage


class Evidence(BaseModel, frozen=True):
    chunk_id: NonEmptyText
    doc_id: NonEmptyText
    designation: NonEmptyText
    pdf_pages: Annotated[tuple[PdfPage, ...], Field(min_length=1)]
    engines: tuple[NonEmptyText, ...] = ()
    variant_note: str | None = None
    section: str | None = None
    source_mode: Literal["operation", "repair", "bench"] | None = None
    context: str | None = None
    text: NonEmptyText
    score: float | None = None
    bm25_score: float | None = None
    cosine_similarity: float | None = None

    @property
    def references(self) -> tuple[Reference, ...]:
        return tuple(
            Reference(manual=self.designation, pdf_page=page) for page in self.pdf_pages
        )


class VerdictColor(StrEnum):
    GREEN = "green"
    YELLOW_PRELIMINARY = "yellow_preliminary"
    RED = "red"
    GREY = "grey"


class Verdict(BaseModel, frozen=True):
    color: VerdictColor
    reasons: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    references: tuple[ManualPage, ...] = ()
    rerecord_recommended: bool = False


class Urgency(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TicketRequest(BaseModel, extra="forbid", frozen=True):
    vehicle_id: NonEmptyText
    session_id: NonEmptyText
    anomaly_type: AnomalyCode
    conclusion: NonEmptyText
    urgency: Urgency
    operations: Annotated[tuple[NonEmptyText, ...], Field(min_length=1)]
    spare_parts: tuple[NonEmptyText, ...]
    references: Annotated[tuple[Reference, ...], Field(min_length=1)]


class TicketState(StrEnum):
    DRAFT = "draft"
    APPROVED = "approved"
    SENDING = "sending"
    CREATED = "created"
    FAILED = "failed"
    UNKNOWN = "unknown"


class TicketDraft(BaseModel, frozen=True):
    draft_id: NonEmptyText
    payload: TicketRequest
    state: TicketState = TicketState.DRAFT


class Ticket(BaseModel, frozen=True):
    ticket_id: NonEmptyText
    status: Literal["created"] = "created"

    @field_validator("ticket_id")
    @classmethod
    def validate_ticket_id(cls, value: str) -> str:
        normalized = normalize_toir_ticket_id(value)
        if normalized is None:
            raise ValueError("Номер заявки ТОиР должен быть в формате TKT-0001.")
        return normalized


class Role(StrEnum):
    MECHANIC = "mechanic"
    CHIEF = "chief"
    ADMIN = "admin"


class User(BaseModel, frozen=True):
    login: NonEmptyText
    role: Role
