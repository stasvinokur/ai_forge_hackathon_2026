"""Лимит вопросов за календарные сутки UTC."""

from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from math import ceil
from typing import Protocol


class QuestionQuotaStore(Protocol):
    def try_consume(self, login: str, *, now: datetime, limit: int) -> bool: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


class DailyQuestionQuota:
    def __init__(
        self,
        store: QuestionQuotaStore,
        limit: int,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._store = store
        self._limit = limit
        self._clock = clock

    def retry_after(self, login: str) -> int | None:
        now = self._clock().astimezone(UTC)
        if self._store.try_consume(login, now=now, limit=self._limit):
            return None
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min, UTC)
        return ceil((midnight - now).total_seconds())
