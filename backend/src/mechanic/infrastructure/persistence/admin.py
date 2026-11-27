"""Запросы журнала без загрузки трейсов для списков и сводки."""

import json
import sqlite3
from datetime import UTC, date, datetime

from mechanic.application.admin import (
    AdminPeriod,
    AdminRank,
    AdminSignal,
    AdminSummary,
    RequestDetail,
    RequestFilters,
    RequestItem,
    SignalResolution,
    SignalState,
)
from mechanic.application.errors import NotFound
from mechanic.application.ports import VehicleRepo
from mechanic.domain.rules.answer_status import AnswerStatus
from mechanic.domain.rules.privacy import JournalRedactor
from mechanic.infrastructure.persistence.database import Database

_VEHICLE_ID = "json_extract(a.details, '$.vehicle_id')"
_STATUS = "json_extract(a.details, '$.answer_status')"
_REFUSAL = "json_extract(a.details, '$.refusal_reason')"
_HAS_ERROR = """(
    json_extract(a.details, '$.interrupted') = 1
    OR json_extract(a.details, '$.error') IS NOT NULL
    OR json_extract(a.details, '$.model_failed') = 1
    OR json_extract(a.details, '$.answer_status') = 'error'
)"""
_BASE = f"""
    SELECT a.id, a.ts, a.login, {_VEHICLE_ID} AS vehicle_id,
        {_STATUS} AS status, {_HAS_ERROR} AS has_error, a.details
    FROM audit_log a
    WHERE a.event = 'agent_turn'
"""
_SIGNALS = f"""
    SELECT a.id AS request_id, {_STATUS} AS type FROM audit_log a
    WHERE a.event = 'agent_turn' AND {_STATUS} IN ('not_found', 'conflict', 'refused')
    UNION ALL
    SELECT a.id, 'error' FROM audit_log a WHERE a.event = 'agent_turn' AND {_HAS_ERROR}
    UNION ALL
    SELECT a.id, 'inapplicable' FROM audit_log a
    WHERE a.event = 'agent_turn' AND {_REFUSAL} = 'inapplicable'
"""
_SIGNAL_REASONS = {
    "not_found": "В руководстве нет подтверждённого ответа.",
    "conflict": "В руководствах указаны разные сведения.",
    "refused": "Помощник отказался отвечать для выбранного двигателя.",
    "error": "Во время обработки запроса произошла ошибка.",
    "inapplicable": "Код отклонения неприменим к двигателю машины.",
}


def _period_filters(period: AdminPeriod) -> tuple[str, list[str]]:
    terms, values = [], []
    for column, value in (("from", period.date_from), ("to", period.date_to)):
        if isinstance(value, datetime):
            boundary = value.astimezone(UTC)
        elif isinstance(value, date):
            boundary = datetime.combine(
                value,
                datetime.min.time() if column == "from" else datetime.max.time(),
                UTC,
            )
        else:
            continue
        terms.append(" AND a.ts >= ?" if column == "from" else " AND a.ts <= ?")
        values.append(boundary.isoformat())
    return "".join(terms), values


class SQLiteAdminJournal:
    def __init__(
        self,
        database: Database,
        redactor: JournalRedactor,
        vehicles: VehicleRepo | None,
    ) -> None:
        self._database = database
        self._redactor = redactor
        self._vehicles = vehicles

    def _context(
        self, row: sqlite3.Row, details: dict[str, object]
    ) -> dict[str, object]:
        vehicle_id = row["vehicle_id"]
        garage_no = details.get("garage_no")
        engine_model = details.get("engine_model")
        if self._vehicles is not None and (garage_no is None or engine_model is None):
            try:
                vehicle = self._vehicles.get_vehicle(vehicle_id)
            except NotFound:
                pass
            else:
                garage_no = garage_no or vehicle.garage_no
                engine_model = engine_model or vehicle.engine_model
        question = details.get("question")
        return {
            "ts": row["ts"],
            "login": row["login"],
            "vehicle_id": vehicle_id,
            "garage_no": garage_no,
            "engine_model": engine_model,
            "question": self._redactor.text(question)
            if isinstance(question, str)
            else "",
        }

    def _item(self, row: sqlite3.Row, details: dict[str, object]) -> dict[str, object]:
        tools = details.get("tools")
        return {
            **self._context(row, details),
            "id": row["id"],
            "session_id": details.get("session_id"),
            "status": row["status"],
            "answer_kind": details.get("answer_kind"),
            "latency_ms": details.get("latency_ms"),
            "tokens_in": details.get("tokens_in"),
            "tokens_out": details.get("tokens_out"),
            "cached_tokens": details.get("cached_tokens"),
            "cost": details.get("cost"),
            "round_count": details.get("round_count"),
            "tool_count": details.get(
                "tool_count", len(tools) if isinstance(tools, list) else 0
            ),
            "has_error": bool(row["has_error"]),
            "interrupted": bool(details.get("interrupted")),
            "draft_id": details.get("draft_id"),
            "ticket_id": row["ticket_id"] or details.get("ticket_id"),
        }

    def list_requests(self, filters: RequestFilters) -> tuple[RequestItem, ...]:
        period_sql, period_params = _period_filters(filters)
        sql = _BASE + period_sql
        params: list[str | int] = list(period_params)
        for expression, value in (
            (_VEHICLE_ID, filters.vehicle_id),
            ("a.login", filters.login),
            (_STATUS, filters.status),
        ):
            if value is not None:
                sql += f" AND {expression} = ?"
                params.append(value)
        sql += " ORDER BY a.ts DESC, a.id DESC LIMIT ? OFFSET ?"
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""
                SELECT requests.*, t.ticket_id FROM ({sql}) AS requests
                LEFT JOIN tickets t ON t.draft_id = json_extract(requests.details, '$.draft_id')
                ORDER BY requests.ts DESC, requests.id DESC
                """,
                (*params, filters.limit, filters.offset),
            ).fetchall()
        return tuple(
            RequestItem.model_validate(self._item(row, json.loads(row["details"])))
            for row in rows
        )

    def get_request(self, request_id: int) -> RequestDetail:
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                f"""
                SELECT requests.*, t.ticket_id, m.content AS answer, tr.trace
                FROM ({_BASE} AND a.id = ?) AS requests
                LEFT JOIN chat_messages m ON m.audit_id = requests.id AND m.role = 'assistant'
                LEFT JOIN agent_turn_traces tr ON tr.audit_id = requests.id
                LEFT JOIN tickets t ON t.draft_id = json_extract(requests.details, '$.draft_id')
                """,
                (request_id,),
            ).fetchone()
        if row is None:
            raise NotFound("Запрос помощника не найден.")
        details = json.loads(row["details"])
        trace = json.loads(row["trace"]) if row["trace"] is not None else {}
        answer = json.loads(row["answer"]) if row["answer"] is not None else None
        sources = details.get("evidence") or (answer.get("citations") if answer else None)
        return RequestDetail.model_validate(
            {
                **self._item(row, details),
                "answer": answer,
                "sources": sources or (),
                "rounds": trace.get("rounds", ()),
                "events": trace.get("events", ()),
                "error": self._redactor.text(details["error"])
                if details.get("error")
                else None,
                "error_detail": self._redactor.text(details["error_detail"])
                if details.get("error_detail")
                else None,
            }
        )

    def list_signals(
        self, state: SignalState, *, offset: int, limit: int
    ) -> tuple[AdminSignal, ...]:
        condition = "IS NULL" if state == "open" else "IS NOT NULL"
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""
                SELECT a.id, a.ts, a.login, {_VEHICLE_ID} AS vehicle_id, a.details,
                    s.type, r.login AS resolved_by, r.resolved_at, r.note
                FROM ({_SIGNALS}) s
                JOIN audit_log a ON a.id = s.request_id
                LEFT JOIN admin_signal_resolutions r ON r.audit_id = a.id AND r.type = s.type
                WHERE r.resolved_at {condition}
                ORDER BY a.ts DESC, a.id DESC, s.type LIMIT ? OFFSET ?
                """,
                (limit, offset),
            ).fetchall()
        signals = []
        for row in rows:
            details = json.loads(row["details"])
            kind = row["type"]
            reason = _SIGNAL_REASONS[kind]
            if kind == "error":
                if details.get("interrupted"):
                    reason = "Обработка запроса прервана."
                elif isinstance(error := details.get("error"), str) and error:
                    reason = self._redactor.text(error)[:320]
                elif details.get("model_failed"):
                    reason = "Вызов модели завершился с ошибкой."
            signals.append(
                AdminSignal.model_validate(
                    {
                        **self._context(row, details),
                        "id": f"{row['id']}:{kind}",
                        "request_id": row["id"],
                        "type": kind,
                        "reason": reason,
                        "state": state,
                        "resolution": {
                            "login": row["resolved_by"],
                            "resolved_at": row["resolved_at"],
                            "note": row["note"],
                        }
                        if row["resolved_at"]
                        else None,
                    }
                )
            )
        return tuple(signals)

    def resolve(
        self, signal_id: str, *, login: str, note: str | None
    ) -> SignalResolution:
        entry, _, kind = signal_id.partition(":")
        if (
            kind not in _SIGNAL_REASONS
            or not entry.isascii()
            or not entry.isdecimal()
            or len(entry) > 19
        ):
            raise NotFound("Сигнал не найден.")
        request_id = int(entry)
        if not 1 <= request_id <= 2**63 - 1:
            raise NotFound("Сигнал не найден.")
        with self._database.connect() as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE")
            if (
                conn.execute(
                    f"SELECT 1 FROM ({_SIGNALS}) s WHERE request_id = ? AND type = ?",
                    (request_id, kind),
                ).fetchone()
                is None
            ):
                raise NotFound("Сигнал не найден.")
            conn.execute(
                """
                INSERT INTO admin_signal_resolutions (audit_id, type, login, resolved_at, note)
                VALUES (?, ?, ?, ?, ?) ON CONFLICT (audit_id, type) DO NOTHING
                """,
                (
                    request_id,
                    kind,
                    login,
                    datetime.now(UTC).isoformat(),
                    self._redactor.text(note) if note else None,
                ),
            )
            row = conn.execute(
                "SELECT login, resolved_at, note FROM admin_signal_resolutions WHERE audit_id = ? AND type = ?",
                (request_id, kind),
            ).fetchone()
        return SignalResolution.model_validate(dict(row))

    def summary(self, period: AdminPeriod) -> AdminSummary:
        period_sql, params = _period_filters(period)
        cte = f"""
            WITH requests AS ({_BASE}{period_sql}),
            by_request AS (
                SELECT request_id, count(*) AS count FROM ({_SIGNALS}) s
                WHERE request_id IN (SELECT id FROM requests)
                GROUP BY request_id
            )
        """
        with self._database.connect(read_only=True) as conn:
            conn.execute("BEGIN")
            counts = dict.fromkeys((*AnswerStatus, "error"), 0)
            counts.update(
                conn.execute(
                    f"SELECT {_STATUS}, count(*) FROM audit_log a WHERE a.event = 'agent_turn'{period_sql} GROUP BY {_STATUS}",
                    params,
                )
            )
            top_requests: list[tuple[AdminRank, ...]] = []
            top_signals: list[tuple[AdminRank, ...]] = []
            for group in ("vehicle_id", "login"):
                rows = conn.execute(
                    f"""
                    {cte}, totals AS (
                        SELECT requests.{group} AS key, count(*) AS requests,
                            coalesce(sum(by_request.count), 0) AS signals
                        FROM requests LEFT JOIN by_request ON by_request.request_id = requests.id
                        GROUP BY requests.{group}
                    ), ranked AS (
                        SELECT *,
                            row_number() OVER (ORDER BY requests DESC, signals DESC, key) AS by_requests,
                            row_number() OVER (ORDER BY signals DESC, requests DESC, key) AS by_signals
                        FROM totals
                    )
                    SELECT * FROM ranked WHERE by_requests <= 10 OR (signals > 0 AND by_signals <= 10)
                    """,
                    params,
                ).fetchall()
                entries = [
                    (
                        AdminRank(key=key, requests=total, signals=signals),
                        by_requests,
                        by_signals,
                    )
                    for key, total, signals, by_requests, by_signals in rows
                ]
                top_requests.append(
                    tuple(
                        rank
                        for rank, pos, _ in sorted(entries, key=lambda entry: entry[1])
                        if pos <= 10
                    )
                )
                top_signals.append(
                    tuple(
                        rank
                        for rank, _, pos in sorted(entries, key=lambda entry: entry[2])
                        if pos <= 10 and rank.signals
                    )
                )
        return AdminSummary(
            counts=counts,
            top_vehicles=top_requests[0],
            top_mechanics=top_requests[1],
            top_vehicles_by_signals=top_signals[0],
            top_mechanics_by_signals=top_signals[1],
        )
