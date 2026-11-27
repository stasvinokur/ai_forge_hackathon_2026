"""Модели запросов и ответов рабочего API."""

from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, Field

from mechanic.application.records import AuditEntry, PartsOffers, StoredTicket
from mechanic.application.use_cases.delay_costs import FleetDelayCost
from mechanic.application.use_cases.mechanic import FleetItem, VehicleHistory
from mechanic.domain.models import (
    AnomalyCode,
    DiagnosisStatus,
    DiagnosticSession,
    NonEmptyText,
    PdfPage,
    Probability,
    SignalQuality,
    Urgency,
    Vehicle,
)
from mechanic.domain.rules.answer_status import AnswerStatus
from mechanic.domain.rules.triage import TriageStatus


class CheckSelection(BaseModel):
    vehicle_id: NonEmptyText
    session_id: NonEmptyText


class ChatRequest(CheckSelection):
    message: NonEmptyText
    draft_requested: bool = False


class InspectionConfirmation(BaseModel):
    inspection_confirmed: Literal[True]


class DraftRevision(BaseModel):
    revision: Annotated[int, Field(gt=0, strict=True)]


class DraftUpdate(DraftRevision):
    urgency_override: Urgency | None = None
    spare_parts: list[str] = Field(default_factory=list)


class VehicleSummary(BaseModel):
    vehicle_id: str
    garage_no: str
    make: str
    model: str | None
    vehicle_type: str
    engine_model: str
    fuel: str
    last_session_id: str | None
    last_checked_at: AwareDatetime | None
    last_status: DiagnosisStatus | None
    triage: TriageStatus

    @classmethod
    def from_vehicle(cls, vehicle: Vehicle, triage: TriageStatus) -> VehicleSummary:
        latest = max(vehicle.sessions, key=lambda check: check.checked_at, default=None)
        return cls(
            **vehicle.model_dump(exclude={"sessions"}),
            last_session_id=latest.session_id if latest else None,
            last_checked_at=latest.checked_at if latest else None,
            last_status=latest.status if latest else None,
            triage=triage,
        )


class TrendPoint(BaseModel, from_attributes=True):
    session_id: str
    checked_at: AwareDatetime
    anomaly_score: Probability | None
    status: DiagnosisStatus

    @classmethod
    def from_check(cls, check: DiagnosticSession) -> Self:
        if check.status == DiagnosisStatus.CHECK_FAILED:
            check = check.model_copy(update={"anomaly_score": None})
        return cls.model_validate(check)


class Session(TrendPoint):
    anomaly_type: AnomalyCode | None
    anomaly_title: str | None
    confidence: Probability | None
    signal_quality: SignalQuality


class VehicleDetail(VehicleSummary):
    sessions: tuple[Session, ...]


class VehicleListItem(VehicleSummary):
    last_anomaly_type: AnomalyCode | None
    last_anomaly_score: Probability | None
    recent_scores: Annotated[tuple[TrendPoint, ...], Field(max_length=8)]
    ticket_ids: tuple[str, ...]
    needs_toir_check: bool

    @classmethod
    def from_item(cls, item: FleetItem) -> VehicleListItem:
        checks = sorted(
            item.vehicle.sessions, key=lambda check: check.checked_at, reverse=True
        )[:8]
        scores = tuple(TrendPoint.from_check(check) for check in reversed(checks))
        return cls(
            **VehicleSummary.from_vehicle(
                item.vehicle, item.triage.status
            ).model_dump(),
            last_anomaly_type=checks[0].anomaly_type if checks else None,
            last_anomaly_score=scores[-1].anomaly_score if scores else None,
            recent_scores=scores,
            ticket_ids=item.tickets.ticket_ids,
            needs_toir_check=item.tickets.needs_toir_check,
        )


class TicketSummary(BaseModel):
    ticket_id: str
    draft_id: str
    session_id: str
    anomaly_type: AnomalyCode
    urgency: Urgency
    state: Literal["created"]
    created_by: str
    created_at: AwareDatetime

    @classmethod
    def from_ticket(cls, ticket: StoredTicket) -> TicketSummary:
        return cls(
            ticket_id=ticket.ticket_id,
            draft_id=ticket.draft_id,
            session_id=ticket.payload.session_id,
            anomaly_type=ticket.payload.anomaly_type,
            urgency=ticket.payload.urgency,
            state="created",
            created_by=ticket.created_by,
            created_at=ticket.created_at,
        )


class Trend(BaseModel):
    points: tuple[TrendPoint, ...]
    threshold: float
    grey_zone: tuple[float, float]
    observation: str


class VehicleHistoryResponse(BaseModel):
    vehicle: VehicleSummary
    checks: tuple[Session, ...]
    tickets: tuple[TicketSummary, ...]
    trend: Trend

    @classmethod
    def from_history(cls, history: VehicleHistory) -> VehicleHistoryResponse:
        threshold = 0.5
        return cls(
            vehicle=VehicleSummary.from_vehicle(history.vehicle, history.triage),
            checks=tuple(Session.from_check(check) for check in history.checks),
            tickets=tuple(
                TicketSummary.from_ticket(ticket) for ticket in history.tickets
            ),
            trend=Trend(
                points=tuple(
                    TrendPoint.from_check(check) for check in reversed(history.checks)
                ),
                threshold=threshold,
                grey_zone=(history.grey_zone_score, threshold),
                observation=history.observation,
            ),
        )


class FleetVehicle(VehicleListItem):
    reason: str
    repeat_codes: tuple[AnomalyCode, ...]
    has_ticket: bool
    delay_cost: FleetDelayCost | None


class FleetCounts(BaseModel):
    normal: int
    attention: int
    quarantine: int
    in_repair: int


class FleetResponse(BaseModel):
    counts: FleetCounts
    vehicles: tuple[FleetVehicle, ...]


class Citation(BaseModel):
    designation: str
    pdf_page: int
    doc_id: str
    chunk_id: str


class StepCitation(Citation):
    excerpt: NonEmptyText = Field(max_length=160)


class CitedStep(BaseModel):
    text: str
    citations: tuple[StepCitation, ...]


class CitedSteps(BaseModel):
    steps: tuple[CitedStep, ...]


class NormConflictRow(BaseModel):
    value: str
    unit: str
    designation: str
    pdf_page: int
    condition: str


class NearestFragment(BaseModel):
    designation: str
    pdf_page: PdfPage
    doc_id: str
    excerpt: str = Field(min_length=1, max_length=160)


class ManufacturerContactCitation(BaseModel):
    organization: NonEmptyText
    quote: NonEmptyText
    citation: Citation


class Answer(BaseModel):
    kind: Literal["direct", "diagnostic"]
    sections: dict[str, str | CitedSteps]
    citations: tuple[Citation, ...]
    refusal_reason: str | None
    status: AnswerStatus | None
    nearest: tuple[NearestFragment, ...] = Field(max_length=3)
    source: Literal["vehicle_memory"] | None = None
    norms_conflict: tuple[NormConflictRow, ...] | None = None
    manufacturer_contact: ManufacturerContactCitation | None = None
    parts_offers: tuple[PartsOffers, ...] | None = None
    parts_search_notice: str | None = None


class ChatMessage(BaseModel):
    role: Literal["user", "agent"]
    text: str
    answer: Answer | None = None
    created_at: AwareDatetime


class AuditRecord(BaseModel):
    ts: AwareDatetime
    login: str
    event: str
    vehicle_id: str | None
    session_id: str | None
    question: str | None
    tools: tuple[str, ...]
    citations: tuple[Citation, ...]
    answer_kind: Literal["direct", "diagnostic"] | None
    ticket_id: str | None
    tokens_in: int | None
    tokens_out: int | None
    cost: str | None
    latency_ms: float | None

    @classmethod
    def from_entry(cls, entry: AuditEntry) -> AuditRecord:
        details = entry.details
        return cls.model_validate(
            {
                "ts": entry.ts,
                "login": entry.login,
                "event": entry.event,
                "vehicle_id": details.get("vehicle_id"),
                "session_id": details.get("session_id"),
                "question": details.get("question"),
                "tools": details.get("tools", []),
                "citations": details.get("evidence", []),
                "answer_kind": details.get("answer_kind"),
                "ticket_id": details.get("ticket_id"),
                "tokens_in": details.get("tokens_in"),
                "tokens_out": details.get("tokens_out"),
                "cost": details.get("cost"),
                "latency_ms": details.get("latency_ms"),
            }
        )
