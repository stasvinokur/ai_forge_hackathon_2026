"""Порты сценариев приложения."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, NotRequired, Protocol, TypedDict

from pydantic import BaseModel, JsonValue

from mechanic.domain.models import (
    Diagnosis,
    Ticket,
    TicketRequest,
    TicketState,
    User,
    Vehicle,
)


class DiagnosticsPort(Protocol):
    async def diagnose(self, vehicle_id: str, session_id: str) -> Diagnosis: ...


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
    def append(self, login: str, event: str, details: Mapping[str, JsonValue]) -> None: ...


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
class LLMResult:
    content: str | None
    tool_calls: tuple[LLMToolCall, ...]
    usage: LLMUsage
    latency_ms: float


class LLMPort(Protocol):
    async def chat(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[LLMTool] = (),
        tool_choice: str = "auto",
    ) -> LLMResult:
        """tool_choice: auto, none, required или имя инструмента."""
        ...
