"""Модели журнала администратора и порт его хранилища."""

from datetime import date, datetime
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, Field, JsonValue, field_validator

from mechanic.domain.rules.answer_status import AnswerStatus

type RequestStatus = AnswerStatus | Literal["error"]
type SignalType = Literal["not_found", "conflict", "refused", "error", "inapplicable"]
type SignalState = Literal["open", "resolved"]


class AdminPeriod(BaseModel, frozen=True):
    date_from: AwareDatetime | date | None = None
    date_to: AwareDatetime | date | None = None

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def parse_boundary(cls, value: object) -> object:
        if isinstance(value, str):
            value = (
                date.fromisoformat(value)
                if len(value) == 10
                else datetime.fromisoformat(value)
            )
        if isinstance(value, datetime) and value.utcoffset() is None:
            raise ValueError("Укажите часовой пояс для времени.")
        return value


class RequestFilters(AdminPeriod, frozen=True):
    vehicle_id: str | None = None
    login: str | None = None
    status: RequestStatus | None = None
    offset: int = Field(default=0, ge=0, le=2**63 - 1)
    limit: int = Field(default=30, ge=1, le=100)


class RequestContext(BaseModel, frozen=True):
    ts: AwareDatetime
    login: str
    vehicle_id: str
    garage_no: str | None
    engine_model: str | None
    question: str


class RequestItem(RequestContext, frozen=True):
    id: int
    session_id: str | None
    status: RequestStatus
    answer_kind: str | None
    latency_ms: float | None
    tokens_in: int | None
    tokens_out: int | None
    cached_tokens: int | None
    cost: str | None
    round_count: int | None
    tool_count: int
    has_error: bool
    interrupted: bool
    draft_id: str | None
    ticket_id: str | None


class TraceUsage(BaseModel, frozen=True):
    prompt: int
    completion: int
    cached_tokens: int
    cost: str | None


class TraceCall(BaseModel, frozen=True):
    id: str
    name: str
    arguments: str
    result: str | None = None
    error: str | None = None
    at_ms: float | None = None


class TraceAttempt(BaseModel, frozen=True):
    number: int
    latency_ms: float
    usage: TraceUsage | None
    error: str | None
    content: str | None = None
    reasoning: str | None = None
    reasoning_field: str | None = None
    tool_calls: tuple[TraceCall, ...] = ()


class TraceRound(TraceAttempt, frozen=True):
    at_ms: float
    prompt_hash: str
    tool_choice: str
    error_detail: str | None
    attempts: tuple[TraceAttempt, ...]


class TraceEvent(BaseModel, frozen=True):
    name: str
    round: int | None
    at_ms: float
    data: str


class RequestDetail(RequestItem, frozen=True):
    answer: dict[str, JsonValue] | None
    sources: tuple[JsonValue, ...]
    rounds: tuple[TraceRound, ...]
    events: tuple[TraceEvent, ...]
    error: str | None
    error_detail: str | None


class SignalResolution(BaseModel, frozen=True):
    login: str
    resolved_at: AwareDatetime
    note: str | None


class AdminSignal(RequestContext, frozen=True):
    id: str
    request_id: int
    type: SignalType
    reason: str
    state: SignalState
    resolution: SignalResolution | None


class AdminRank(BaseModel, frozen=True):
    key: str
    requests: int
    signals: int


class AdminSummary(BaseModel, frozen=True):
    counts: dict[RequestStatus, int]
    top_vehicles: tuple[AdminRank, ...]
    top_mechanics: tuple[AdminRank, ...]
    top_vehicles_by_signals: tuple[AdminRank, ...]
    top_mechanics_by_signals: tuple[AdminRank, ...]


class AdminJournal(Protocol):
    def list_requests(self, filters: RequestFilters) -> tuple[RequestItem, ...]: ...

    def get_request(self, request_id: int) -> RequestDetail: ...

    def list_signals(
        self, state: SignalState, *, offset: int, limit: int
    ) -> tuple[AdminSignal, ...]: ...

    def resolve(
        self, signal_id: str, *, login: str, note: str | None
    ) -> SignalResolution: ...

    def summary(self, period: AdminPeriod) -> AdminSummary: ...
