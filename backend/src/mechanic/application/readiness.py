"""Состояние зависимостей и итоговая готовность API."""

from typing import Literal, Protocol

from pydantic import BaseModel


class ReadinessCheck(BaseModel, frozen=True):
    name: str
    ok: bool
    critical: bool
    detail: str
    latency_ms: int


class ReadinessPort(Protocol):
    async def checks(self) -> tuple[ReadinessCheck, ...]: ...


class ReadinessSummary(BaseModel, frozen=True):
    status: Literal["ready", "degraded", "not_ready"]


class ReadinessReport(ReadinessSummary, frozen=True):
    checks: tuple[ReadinessCheck, ...]


async def assess_readiness(port: ReadinessPort) -> ReadinessReport:
    checks = await port.checks()
    if any(check.critical and not check.ok for check in checks):
        status = "not_ready"
    elif any(not check.ok for check in checks):
        status = "degraded"
    else:
        status = "ready"
    return ReadinessReport(status=status, checks=checks)
