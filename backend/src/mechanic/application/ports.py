"""Порты сценариев приложения."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Literal, NotRequired, Protocol, TypedDict

from pydantic import BaseModel, JsonValue

from mechanic.application.access import (
    AccessEvent,
    AccessEventData,
    AccessFilters,
    AccessVisit,
)
from mechanic.application.errors import ExternalServiceError
from mechanic.application.parts import DraftParts
from mechanic.application.records import (
    AuditEntry,
    CheckContext,
    PartsOffer,
    StoredDraft,
    StoredExchange,
    StoredMessage,
    StoredTicket,
    TicketHistoryEntry,
    TurnKind,
    VehicleTickets,
)
from mechanic.domain.models import (
    Diagnosis,
    Evidence,
    Ticket,
    TicketDraft,
    TicketRequest,
    TicketState,
    User,
    Vehicle,
)
from mechanic.domain.prices import FleetPrice, FleetPriceInput
from mechanic.domain.rules.price_benchmark import (
    DesignationPrices,
    FailureCost,
    LaborRate,
    PriceBenchmark,
)


class AccessLog(Protocol):
    def record(self, events: tuple[AccessEventData, ...]) -> None: ...

    def list_events(self, filters: AccessFilters) -> tuple[AccessEvent, ...]: ...

    def list_visits(self, filters: AccessFilters) -> tuple[AccessVisit, ...]: ...


class DiagnosticsPort(Protocol):
    async def diagnose(self, vehicle_id: str, session_id: str) -> Diagnosis: ...


class PartsSearchPort(Protocol):
    async def search(self, query: str) -> Sequence[PartsOffer]:
        """Ищет предложения. При недоступности поднимает ExternalServiceError."""
        ...


class PriceBenchmarkPort(Protocol):
    @property
    def available(self) -> bool: ...

    @property
    def source_note(self) -> str: ...

    def for_designation(
        self, designation: str, *, include_repair_kits: bool = False
    ) -> DesignationPrices: ...

    def for_analogs(self, category: str, engine_model: str) -> PriceBenchmark: ...

    def labor_rate(self) -> LaborRate: ...

    def engine_assembly(self, engine_model: str) -> PriceBenchmark: ...

    def failure_cost(self, category: str, engine_model: str) -> FailureCost | None: ...


class FleetPriceStore(Protocol):
    def list_prices(self) -> tuple[FleetPrice, ...]: ...

    def save_price(
        self, designation: str, price: FleetPriceInput, *, login: str
    ) -> FleetPrice: ...

    def delete_price(self, designation: str, *, login: str) -> None: ...


class HighlightStatus(StrEnum):
    FOUND = "found"
    PARTIAL = "partial"
    NOT_FOUND = "not_found"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class RenderedPage:
    png: bytes
    highlight: HighlightStatus


class PageRendererPort(Protocol):
    def render_with_highlight(
        self, doc_id: str, pdf_page: int, highlight: str | None = None
    ) -> RenderedPage:
        """Возвращает PNG страницы (нумерация от 1) и статус подсветки.

        Если документ или страница отсутствует, поднимает NotFound.
        """
        ...


class ToirPort(Protocol):
    async def create_ticket(
        self, request: TicketRequest
    ) -> Ticket | Literal[TicketState.UNKNOWN]:
        """Отправляет подтверждённую заявку. При таймауте возвращает UNKNOWN."""
        ...


class VehicleRepo(Protocol):
    def list_vehicles(self) -> tuple[Vehicle, ...]: ...

    def get_vehicle(self, vehicle_id: str) -> Vehicle:
        """Возвращает карточку с историей проверок или поднимает NotFound."""
        ...


class UserRepo(Protocol):
    def get(self, login: str) -> tuple[User, str] | None:
        """Возвращает пользователя и хеш его пароля."""
        ...

    def has_consent(self, login: str) -> bool: ...

    def record_consent(self, login: str) -> None:
        """Однократно сохраняет согласие и соответствующее событие аудита атомарно."""
        ...


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...

    def verify(self, password: str, password_hash: str | None) -> bool: ...


class TokenIssuer(Protocol):
    def issue(self, login: str) -> str: ...

    def verify(self, token: str) -> str | None: ...


class AuditLog(Protocol):
    def append(
        self, login: str, event: str, details: Mapping[str, JsonValue]
    ) -> None: ...


class MechanicStore(Protocol):
    def get_check(self, vehicle_id: str, session_id: str) -> CheckContext | None: ...

    def save_check(self, check: CheckContext) -> None: ...

    def record_turn(
        self,
        login: str,
        vehicle_id: str,
        session_id: str | None,
        question: str,
        answer: dict[str, JsonValue] | None,
        details: Mapping[str, JsonValue],
        *,
        turn_kind: TurnKind = "exchange",
        trace: Mapping[str, JsonValue] | None = None,
    ) -> None: ...

    def list_messages(
        self, vehicle_id: str, session_id: str | None
    ) -> tuple[StoredMessage, ...]: ...

    def list_recent_exchanges(
        self, vehicle_id: str, limit: int
    ) -> tuple[StoredExchange, ...]:
        """Возвращает содержательные ходы по машине от новых к старым."""
        ...

    def has_confirmed_inspection(self, vehicle_id: str, session_id: str) -> bool: ...

    def record_inspection(self, login: str, diagnosis: Diagnosis) -> None: ...

    def save_draft(
        self,
        draft: TicketDraft,
        *,
        login: str,
        inspection_confirmed: bool,
        cited_evidence: tuple[Evidence, ...],
        parts: DraftParts | None = None,
    ) -> StoredDraft: ...

    def get_draft(self, draft_id: str) -> StoredDraft: ...

    def latest_draft(self, vehicle_id: str, session_id: str) -> StoredDraft | None: ...

    def revise_draft(
        self, draft: StoredDraft, *, login: str, expected_state: TicketState
    ) -> StoredDraft: ...

    def start_sending(self, draft: StoredDraft, *, login: str) -> bool:
        """Резервирует единственную отправку для текущей ревизии и сессии."""
        ...

    def finish_sending(self, draft: StoredDraft, *, login: str) -> None: ...

    def list_tickets(
        self, vehicle_id: str | None = None
    ) -> tuple[StoredTicket, ...]: ...

    def vehicle_tickets(self) -> dict[str, VehicleTickets]: ...

    def list_cost_drafts(self) -> tuple[StoredDraft, ...]: ...

    def find_part_drafts(self, designation: str) -> tuple[StoredDraft, ...]: ...

    def list_ticket_history(self, vehicle_id: str) -> tuple[TicketHistoryEntry, ...]: ...

    def list_audit(
        self,
        *,
        limit: int,
        offset: int = 0,
        vehicle_id: str | None = None,
        event: str | None = None,
    ) -> tuple[AuditEntry, ...]: ...


@dataclass(frozen=True, slots=True)
class LLMTool:
    name: str
    description: str
    parameters: type[BaseModel]


@dataclass(frozen=True, slots=True)
class LLMToolCall:
    id: str
    name: str
    arguments: str


class SystemMessage(TypedDict):
    role: Literal["system"]
    content: str


class UserMessage(TypedDict):
    role: Literal["user"]
    content: str


class AssistantMessage(TypedDict):
    role: Literal["assistant"]
    content: str | None
    tool_calls: NotRequired[Sequence[LLMToolCall]]


class ToolMessage(TypedDict):
    role: Literal["tool"]
    tool_call_id: str
    content: str


type LLMMessage = SystemMessage | UserMessage | AssistantMessage | ToolMessage


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """Токены всех попыток и оценка стоимости в USD. None при неполных данных."""

    prompt: int
    completion: int
    cached_tokens: int
    cost: Decimal | None


@dataclass(frozen=True, slots=True)
class LLMAttempt:
    latency_ms: float
    usage: LLMUsage | None
    content: str | None = None
    tool_calls: tuple[LLMToolCall, ...] = ()
    reasoning: str | None = None
    reasoning_field: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class LLMResult:
    content: str | None
    tool_calls: tuple[LLMToolCall, ...]
    usage: LLMUsage
    latency_ms: float
    error_detail: str | None = field(default=None, kw_only=True)
    reasoning: str | None = field(default=None, kw_only=True)
    reasoning_field: str | None = field(default=None, kw_only=True)
    attempts: tuple[LLMAttempt, ...] = field(default=(), kw_only=True)


class LLMRequestError(ExternalServiceError):
    """Безопасные сведения о запросе модели для журнала хода."""

    usage: LLMUsage | None = None
    error_detail: str | None = None
    attempts: tuple[LLMAttempt, ...] = ()


class LLMUnavailableError(LLMRequestError):
    """Модель недоступна, ход можно завершить без неё."""


class LLMPort(Protocol):
    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        """tool_choice: auto, none, required или имя инструмента."""
        ...
