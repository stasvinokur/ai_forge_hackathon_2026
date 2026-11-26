"""Ограничение попыток входа по IP в скользящем окне."""

from collections import deque
from math import ceil
from threading import Lock
from time import monotonic

_ATTEMPTS = 5
_WINDOW_SECONDS = 60


class LoginRateLimiter:
    def __init__(self) -> None:
        self._attempts: dict[str, deque[float]] = {}
        self._next_cleanup = 0.0
        self._lock = Lock()

    def retry_after(self, ip: str) -> int | None:
        with self._lock:
            now = monotonic()
            cutoff = now - _WINDOW_SECONDS
            if now >= self._next_cleanup:
                self._attempts = {
                    ip: attempts
                    for ip, attempts in self._attempts.items()
                    if attempts[-1] > cutoff
                }
                self._next_cleanup = now + _WINDOW_SECONDS

            attempts = self._attempts.setdefault(ip, deque())
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            if len(attempts) >= _ATTEMPTS:
                return ceil(attempts[0] - cutoff)
            attempts.append(now)
            return None
