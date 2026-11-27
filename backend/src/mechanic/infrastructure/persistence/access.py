"""Хранение журнала посещений в SQLite."""

import json
from datetime import UTC, datetime, timedelta
from sqlite3 import Row
from threading import Lock
from time import monotonic

from mechanic.application.access import (
    AccessEvent,
    AccessEventData,
    AccessFilters,
    AccessVisit,
)
from mechanic.infrastructure.persistence.database import Database

_PURGE_INTERVAL_SECONDS = 3600
_WRITE_TIMEOUT_SECONDS = 0.25


def _utc_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="microseconds")


def _where(filters: AccessFilters) -> tuple[str, list[str]]:
    conditions: list[str] = []
    params: list[str] = []
    for condition, value in (
        ("login = ?", filters.login),
        ("ip = ?", filters.ip),
        ("ts >= ?", _utc_text(filters.date_from) if filters.date_from else None),
        ("ts < ?", _utc_text(filters.date_to) if filters.date_to else None),
    ):
        if value is not None:
            conditions.append(condition)
            params.append(value)
    if filters.kind:
        kinds = dict.fromkeys(filters.kind)
        placeholders = ", ".join("?" for _ in kinds)
        conditions.append(f"kind IN ({placeholders})")
        params.extend(kinds)
    return " AND ".join(conditions) or "1", params


def _device(user_agent: str) -> tuple[str | None, str | None]:
    browser = next(
        (
            name
            for name, markers in (
                ("Edge", ("Edg/", "EdgA/", "EdgiOS/", "Edge/")),
                ("Opera", ("OPR/", "Opera/", "OPiOS/")),
                ("Яндекс Браузер", ("YaBrowser/",)),
                ("Samsung Internet", ("SamsungBrowser/",)),
                ("Chrome", ("Chrome/", "CriOS/", "Chromium/")),
                ("Firefox", ("Firefox/", "FxiOS/")),
                ("Safari", ("Safari/",)),
            )
            if any(marker in user_agent for marker in markers)
        ),
        None,
    )
    os = next(
        (
            name
            for name, markers in (
                ("Android", ("Android",)),
                ("iOS", ("iPhone", "iPad", "iPod")),
                ("Windows", ("Windows",)),
                ("ChromeOS", ("CrOS",)),
                ("macOS", ("Macintosh", "Mac OS X")),
                ("Linux", ("Linux",)),
            )
            if any(marker in user_agent for marker in markers)
        ),
        None,
    )
    return browser, os


class SQLiteAccessLog:
    def __init__(self, database: Database, retention_days: int) -> None:
        self._database = database
        self._retention = timedelta(days=retention_days)
        self._next_purge = float("-inf")
        self._purge_lock = Lock()

    def purge_expired(self) -> None:
        with self._purge_lock:
            now = monotonic()
            if now < self._next_purge:
                return
            self._next_purge = now + _PURGE_INTERVAL_SECONDS
            cutoff = _utc_text(datetime.now(UTC) - self._retention)
            with self._database.connect(timeout=_WRITE_TIMEOUT_SECONDS) as conn:
                conn.execute("DELETE FROM access_events WHERE ts < ?", (cutoff,))

    def record(self, events: tuple[AccessEventData, ...]) -> None:
        with self._database.connect(timeout=_WRITE_TIMEOUT_SECONDS) as conn:
            conn.executemany(
                """
                INSERT INTO access_events (
                    ts, kind, login, role, method, path, route, status, duration_ms,
                    ip, user_agent, session_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        _utc_text(event.ts),
                        event.kind,
                        event.login,
                        event.role,
                        event.method,
                        event.path,
                        event.route,
                        event.status,
                        event.duration_ms,
                        event.ip,
                        event.user_agent,
                        event.session_hash,
                    )
                    for event in events
                ],
            )
        self.purge_expired()

    def list_events(self, filters: AccessFilters) -> tuple[AccessEvent, ...]:
        where, params = _where(filters)
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = Row
            rows = conn.execute(
                f"SELECT * FROM access_events WHERE {where} ORDER BY ts DESC, id DESC "
                "LIMIT ? OFFSET ?",
                (*params, filters.limit, filters.offset),
            )
            return tuple(AccessEvent(**dict(row)) for row in rows)

    def list_visits(self, filters: AccessFilters) -> tuple[AccessVisit, ...]:
        where, params = _where(filters)
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = Row
            rows = conn.execute(
                f"""
                WITH events AS MATERIALIZED (
                    SELECT *, json_array(
                        session_hash,
                        CASE WHEN session_hash IS NULL THEN ip END,
                        CASE WHEN session_hash IS NULL THEN user_agent END
                    ) AS visit_key
                    FROM access_events WHERE {where}
                ), ranked AS (
                    SELECT *, MIN(ts) OVER visit AS first_at,
                        COUNT(*) OVER visit AS event_count,
                        ROW_NUMBER() OVER (visit ORDER BY ts DESC, id DESC) AS row_num
                    FROM events WINDOW visit AS (PARTITION BY visit_key)
                )
                SELECT id, CASE WHEN session_hash IS NOT NULL THEN login END AS login,
                    role, ip, user_agent, first_at, ts AS last_at, event_count,
                    (SELECT json_group_array(path ORDER BY ts, id) FROM (
                        SELECT path, ts, id FROM events
                        WHERE visit_key = ranked.visit_key AND kind = 'page'
                        ORDER BY ts DESC, id DESC LIMIT 20
                    )) AS pages
                FROM ranked WHERE row_num = 1 ORDER BY last_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (*params, filters.limit, filters.offset),
            )
            visits: list[AccessVisit] = []
            for row in rows:
                visit = dict(row)
                browser, os = _device(visit.pop("user_agent"))
                visit["pages"] = json.loads(visit["pages"])
                visits.append(AccessVisit(**visit, browser=browser, os=os))
            return tuple(visits)
