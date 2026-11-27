"""Контракты журнала посещений стенда."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from mechanic.domain.models import Role

type AccessKind = Literal["api", "page", "login", "login_failed", "logout"]


class AccessEventData(BaseModel, frozen=True):
    ts: AwareDatetime
    kind: AccessKind
    login: str | None
    role: Role | None
    method: str
    path: str
    route: str | None
    status: int
    duration_ms: int
    ip: str | None
    user_agent: str
    session_hash: str | None


class AccessEvent(AccessEventData, frozen=True):
    id: int


class AccessFilters(BaseModel, frozen=True):
    login: str | None = None
    kind: tuple[AccessKind, ...] = ()
    ip: str | None = None
    date_from: AwareDatetime | None = Field(
        default=None, alias="from", description="Начало периода (включительно)."
    )
    date_to: AwareDatetime | None = Field(
        default=None, alias="to", description="Конец периода (исключительно)."
    )
    limit: int = Field(default=30, ge=1, le=200)
    offset: int = Field(default=0, ge=0, le=2**63 - 1)


class AccessVisit(BaseModel, frozen=True):
    id: int
    login: str | None
    role: Role | None
    ip: str | None
    browser: str | None
    os: str | None
    first_at: AwareDatetime
    last_at: AwareDatetime
    event_count: int
    pages: tuple[str, ...]
