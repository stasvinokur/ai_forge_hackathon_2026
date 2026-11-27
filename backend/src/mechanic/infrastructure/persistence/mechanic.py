"""История чата, жизненный цикл заявки и журнал в SQLite."""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pydantic import JsonValue, TypeAdapter

from mechanic.application.errors import UNKNOWN_TICKET_MESSAGE, DraftConflict, NotFound
from mechanic.application.parts import DraftParts
from mechanic.application.records import (
    AuditEntry,
    CheckContext,
    StoredDraft,
    StoredExchange,
    StoredMessage,
    StoredTicket,
    TicketHistoryEntry,
    TurnKind,
    VehicleTickets,
    answer_text,
)
from mechanic.domain.models import (
    Diagnosis,
    Evidence,
    TicketDraft,
    TicketRequest,
    TicketState,
)
from mechanic.domain.prices import normalize_designation
from mechanic.domain.rules.privacy import JournalRedactor
from mechanic.infrastructure.persistence.database import Database, append_audit

_EVIDENCE = TypeAdapter(tuple[Evidence, ...])
_SENDING_TIMEOUT = timedelta(minutes=2)
_INSPECTION_SQL = """
    SELECT 1 FROM audit_log WHERE event = 'inspection_confirmed'
      AND json_extract(details, '$.vehicle_id') = ?
      AND json_extract(details, '$.session_id') = ?
"""
_DRAFT_SQL = """
    SELECT d.*, t.ticket_id FROM ticket_drafts AS d
    LEFT JOIN tickets AS t ON t.draft_id = d.draft_id
"""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _mask_answer(value: JsonValue, redactor: JournalRedactor) -> JsonValue:
    if isinstance(value, str):
        return redactor.text(value)
    if isinstance(value, list):
        return [_mask_answer(item, redactor) for item in value]
    if isinstance(value, dict):
        return {
            key: item
            if key in {"doc_id", "chunk_id", "designation"}
            else _mask_answer(item, redactor)
            for key, item in value.items()
        }
    return value


def _content_hash(payload: TicketRequest) -> str:
    canonical = json.dumps(payload.model_dump(mode="json"), sort_keys=True)
    return sha256(canonical.encode("utf-8")).hexdigest()


def _draft_details(draft: StoredDraft) -> dict[str, JsonValue]:
    return {
        "draft_id": draft.draft_id,
        "vehicle_id": draft.payload.vehicle_id,
        "session_id": draft.payload.session_id,
        "revision": draft.revision,
        "state": draft.state,
        "recommended_urgency": draft.recommended_urgency,
        "urgency_override": draft.urgency_override,
        "urgency": draft.payload.urgency,
        "ticket_id": draft.ticket_id,
        "message": draft.message,
    }


class SQLiteMechanicStore:
    def __init__(self, database: Database, redactor: JournalRedactor | None = None) -> None:
        self._database = database
        self._redactor = redactor or JournalRedactor()

    def get_check(self, vehicle_id: str, session_id: str) -> CheckContext | None:
        with self._database.connect() as conn:
            row = conn.execute(
                """
                SELECT snapshot FROM diagnosis_snapshots
                WHERE vehicle_id = ? AND session_id = ?
                """,
                (vehicle_id, session_id),
            ).fetchone()
        return CheckContext.model_validate_json(row[0]) if row is not None else None

    def save_check(self, check: CheckContext) -> None:
        with self._database.connect() as conn:
            conn.execute(
                """
                INSERT INTO diagnosis_snapshots (vehicle_id, session_id, snapshot)
                VALUES (?, ?, ?)
                ON CONFLICT (vehicle_id, session_id) DO UPDATE SET snapshot = excluded.snapshot
                """,
                (
                    check.diagnosis.vehicle_id,
                    check.diagnosis.session_id,
                    check.model_dump_json(include=set(CheckContext.model_fields)),
                ),
            )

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
    ) -> None:
        question = self._redactor.text(question)
        metadata = dict(details)
        for key in ("error", "error_detail", "evidence", "tools"):
            if key in metadata:
                metadata[key] = _mask_answer(metadata[key], self._redactor)
        if metadata.get("interrupted") or answer is None:
            metadata["answer_status"] = "error"
        else:
            metadata["answer_status"] = answer.get("status") or "partial"
            metadata["refusal_reason"] = answer.get("refusal_reason")
        with self._database.connect() as conn:
            audit_id = append_audit(
                conn,
                _utc_now(),
                login,
                "agent_turn",
                {
                    **metadata,
                    "vehicle_id": vehicle_id,
                    "session_id": session_id,
                    "question": question,
                },
            )
            if trace is not None:
                conn.execute(
                    "INSERT INTO agent_turn_traces (audit_id, trace) VALUES (?, ?)",
                    (audit_id, json.dumps(dict(trace), ensure_ascii=False)),
                )
            messages: list[tuple[str, JsonValue]] = [("user", question)]
            if answer is not None:
                messages.append(("assistant", _mask_answer(answer, self._redactor)))
            conn.executemany(
                """
                INSERT INTO chat_messages (audit_id, vehicle_id, session_id, role, content, turn_kind)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    (
                        audit_id,
                        vehicle_id,
                        session_id,
                        role,
                        json.dumps(content, ensure_ascii=False),
                        turn_kind,
                    )
                    for role, content in messages
                ),
            )

    def list_messages(
        self, vehicle_id: str, session_id: str | None
    ) -> tuple[StoredMessage, ...]:
        with self._database.connect() as conn:
            rows = conn.execute(
                """
                SELECT m.role, m.content, a.ts FROM chat_messages AS m
                JOIN audit_log AS a ON a.id = m.audit_id
                WHERE m.vehicle_id = ? AND m.session_id IS ?
                ORDER BY m.id
                """,
                (vehicle_id, session_id),
            ).fetchall()
        messages: list[StoredMessage] = []
        for role, encoded, ts in rows:
            content = json.loads(encoded)
            if role == "user":
                messages.append(StoredMessage(role="user", text=content, created_at=ts))
            else:
                messages.append(
                    StoredMessage(
                        role="agent",
                        text=answer_text(content["sections"]),
                        answer=content,
                        created_at=ts,
                    )
                )
        return tuple(messages)

    def has_confirmed_inspection(self, vehicle_id: str, session_id: str) -> bool:
        with self._database.connect() as conn:
            return (
                conn.execute(_INSPECTION_SQL, (vehicle_id, session_id)).fetchone()
                is not None
            )

    def list_recent_exchanges(
        self, vehicle_id: str, limit: int
    ) -> tuple[StoredExchange, ...]:
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                WITH recent AS (
                    SELECT id, audit_id, vehicle_id, session_id, content
                    FROM chat_messages
                    WHERE vehicle_id = ? AND role = 'user' AND turn_kind = 'exchange'
                    ORDER BY id DESC LIMIT ?
                )
                SELECT q.id, a.ts AS created_at, a.login, q.session_id,
                    json_extract(q.content, '$') AS question,
                    COALESCE(a.details ->> '$.answer_status', reply.content ->> '$.status',
                        CASE WHEN reply.id IS NULL THEN 'error' ELSE 'partial' END) AS status,
                    COALESCE(reply.content -> '$.sections', '{}') AS sections,
                    a.details ->> '$.draft_id' AS draft_id,
                    EXISTS (
                        SELECT 1 FROM audit_log AS i WHERE i.event = 'inspection_confirmed'
                        -- Без TEXT affinity SQLite использует составной индекс выражений.
                        AND json_extract(i.details, '$.vehicle_id') = +q.vehicle_id
                        AND json_extract(i.details, '$.session_id') = +q.session_id
                    ) AS inspection_confirmed
                FROM recent AS q
                JOIN audit_log AS a ON a.id = q.audit_id
                LEFT JOIN chat_messages AS reply
                    ON reply.audit_id = q.audit_id AND reply.role = 'assistant'
                ORDER BY q.id DESC
                """,
                (vehicle_id, limit),
            ).fetchall()
        return tuple(
            StoredExchange.model_validate(
                {
                    **row,
                    "question": self._redactor.text(row["question"]),
                    "sections": self._redactor.value(json.loads(row["sections"])),
                }
            )
            for row in rows
        )

    def record_inspection(self, login: str, diagnosis: Diagnosis) -> None:
        with self._database.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            key = (diagnosis.vehicle_id, diagnosis.session_id)
            if conn.execute(_INSPECTION_SQL, key).fetchone() is None:
                append_audit(
                    conn,
                    _utc_now(),
                    login,
                    "inspection_confirmed",
                    {
                        "vehicle_id": diagnosis.vehicle_id,
                        "session_id": diagnosis.session_id,
                        "anomaly_type": diagnosis.anomaly_type,
                    },
                )

    def save_draft(
        self,
        draft: TicketDraft,
        *,
        login: str,
        inspection_confirmed: bool,
        cited_evidence: tuple[Evidence, ...],
        parts: DraftParts | None = None,
    ) -> StoredDraft:
        saved = StoredDraft(
            draft_id=draft.draft_id,
            payload=draft.payload,
            revision=1,
            content_hash=_content_hash(draft.payload),
            cited_evidence=cited_evidence,
            parts=parts or DraftParts.from_request(draft.payload, cited_evidence),
            inspection_confirmed=inspection_confirmed,
            recommended_urgency=draft.payload.urgency,
            urgency_override=None,
            created_by=login,
        )
        with self._database.connect() as conn:
            conn.execute(
                """
                INSERT INTO ticket_drafts (
                    draft_id, session_id, state, revision, content_hash, payload, evidence,
                    inspection_confirmed, recommended_urgency, created_by, created_at, parts
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    saved.draft_id,
                    saved.payload.session_id,
                    saved.state,
                    saved.revision,
                    saved.content_hash,
                    saved.payload.model_dump_json(),
                    _EVIDENCE.dump_json(saved.cited_evidence).decode("utf-8"),
                    saved.inspection_confirmed,
                    saved.recommended_urgency,
                    login,
                    _utc_now(),
                    saved.parts.model_dump_json(),
                ),
            )
        return saved

    def get_draft(self, draft_id: str) -> StoredDraft:
        with self._database.connect() as conn:
            self._recover_stale_sending(conn)
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                _DRAFT_SQL + "WHERE d.draft_id = ?", (draft_id,)
            ).fetchone()
        if row is None:
            raise NotFound("Черновик заявки не найден.")
        return self._parse_draft(row)

    def latest_draft(self, vehicle_id: str, session_id: str) -> StoredDraft | None:
        with self._database.connect() as conn:
            self._recover_stale_sending(conn)
            conn.row_factory = sqlite3.Row
            # Карточка с резервом отправки важнее более нового черновика.
            row = conn.execute(
                _DRAFT_SQL
                + """
                WHERE d.session_id = ? AND json_extract(d.payload, '$.vehicle_id') = ?
                ORDER BY (d.state IN ('sending', 'created', 'unknown')) DESC,
                    d.created_at DESC, d.rowid DESC
                LIMIT 1
                """,
                (session_id, vehicle_id),
            ).fetchone()
        return self._parse_draft(row) if row is not None else None

    @staticmethod
    def _parse_draft(row: sqlite3.Row) -> StoredDraft:
        data = dict(row)
        payload = TicketRequest.model_validate_json(data["payload"])
        cited_evidence = _EVIDENCE.validate_json(data["evidence"])
        data["payload"] = payload
        data["cited_evidence"] = cited_evidence
        data["parts"] = (
            DraftParts.model_validate_json(data["parts"])
            if data["parts"] is not None
            else DraftParts.from_request(payload, cited_evidence)
        )
        return StoredDraft.model_validate(data)

    def revise_draft(
        self, draft: StoredDraft, *, login: str, expected_state: TicketState
    ) -> StoredDraft:
        saved = draft.model_copy(update={"content_hash": _content_hash(draft.payload)})
        with self._database.connect() as conn:
            updated = conn.execute(
                """
                UPDATE ticket_drafts SET state = 'draft', revision = ?, content_hash = ?,
                    payload = ?, parts = ?, urgency_override = ?, message = NULL,
                    sending_at = NULL
                WHERE draft_id = ? AND revision = ? AND state = ?
                  AND state IN ('draft', 'approved', 'failed')
                """,
                (
                    saved.revision,
                    saved.content_hash,
                    saved.payload.model_dump_json(),
                    saved.parts.model_dump_json(),
                    saved.urgency_override,
                    saved.draft_id,
                    saved.revision - 1,
                    expected_state,
                ),
            )
            if updated.rowcount != 1:
                raise DraftConflict(
                    "Черновик изменился или уже отправляется. Обновите карточку."
                )
            append_audit(
                conn,
                _utc_now(),
                login,
                "draft_updated",
                {**_draft_details(saved), "spare_parts": list(saved.payload.spare_parts)},
            )
        return saved

    def start_sending(self, draft: StoredDraft, *, login: str) -> bool:
        ts = _utc_now()
        with self._database.connect() as conn:
            try:
                updated = conn.execute(
                    """
                    UPDATE ticket_drafts SET state = 'sending', sending_at = ?
                    WHERE draft_id = ? AND revision = ? AND content_hash = ?
                      AND state IN ('draft', 'approved')
                    """,
                    (ts, draft.draft_id, draft.revision, draft.content_hash),
                )
            except sqlite3.IntegrityError as error:
                # Единственный изменяемый уникальный ключ — резерв по session_id.
                if error.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    return False
                raise
            if updated.rowcount != 1:
                return False
            append_audit(conn, ts, login, "ticket_sending", _draft_details(draft))
        return True

    def finish_sending(self, draft: StoredDraft, *, login: str) -> None:
        ts = _utc_now()
        with self._database.connect() as conn:
            updated = conn.execute(
                """
                UPDATE ticket_drafts SET state = ?, message = ?
                WHERE draft_id = ? AND revision = ?
                  AND (state = 'sending' OR (state = 'unknown' AND ? IN ('created', 'failed')))
                """,
                (
                    draft.state,
                    draft.message,
                    draft.draft_id,
                    draft.revision,
                    draft.state,
                ),
            )
            if updated.rowcount != 1:
                if (
                    draft.state == "unknown"
                    and conn.execute(
                        """
                    SELECT 1 FROM ticket_drafts
                    WHERE draft_id = ? AND revision = ? AND state = 'unknown'
                    """,
                        (draft.draft_id, draft.revision),
                    ).fetchone()
                ):
                    return
                raise DraftConflict("Состояние отправки заявки изменилось.")
            if draft.ticket_id is not None:
                conn.execute(
                    """
                    INSERT INTO tickets (session_id, draft_id, ticket_id, vehicle_id,
                        payload, created_by, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        draft.payload.session_id,
                        draft.draft_id,
                        draft.ticket_id,
                        draft.payload.vehicle_id,
                        draft.payload.model_dump_json(),
                        login,
                        ts,
                    ),
                )
            append_audit(
                conn, ts, login, f"ticket_{draft.state}", _draft_details(draft)
            )

    def recover_stale_sending(self) -> None:
        with self._database.connect() as conn:
            self._recover_stale_sending(conn)

    @staticmethod
    def _recover_stale_sending(conn: sqlite3.Connection) -> None:
        now = datetime.now(UTC)
        cutoff = (now - _SENDING_TIMEOUT).isoformat()
        rows = conn.execute(
            """
            UPDATE ticket_drafts SET state = 'unknown', message = ?
            WHERE state = 'sending' AND sending_at < ?
            RETURNING draft_id, revision, session_id, json_extract(payload, '$.vehicle_id')
            """,
            (UNKNOWN_TICKET_MESSAGE, cutoff),
        ).fetchall()
        for draft_id, revision, session_id, vehicle_id in rows:
            append_audit(
                conn,
                now.isoformat(),
                "system",
                "ticket_unknown",
                {
                    "draft_id": draft_id,
                    "revision": revision,
                    "vehicle_id": vehicle_id,
                    "session_id": session_id,
                    "state": "unknown",
                    "message": UNKNOWN_TICKET_MESSAGE,
                    "reason": "Отправка не завершилась за две минуты.",
                },
            )

    def list_ticket_history(self, vehicle_id: str) -> tuple[TicketHistoryEntry, ...]:
        cutoff = (datetime.now(UTC) - _SENDING_TIMEOUT).isoformat()
        with self._database.connect(read_only=True) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT d.draft_id, t.ticket_id, d.session_id,
                    CASE WHEN d.state = 'sending' AND d.sending_at < ? THEN 'unknown'
                        ELSE d.state END AS state,
                    json_extract(d.payload, '$.anomaly_type') AS anomaly_type,
                    COALESCE(t.created_by, d.created_by) AS created_by,
                    COALESCE(t.created_at, d.created_at) AS created_at
                FROM ticket_drafts AS d
                LEFT JOIN tickets AS t ON t.draft_id = d.draft_id
                WHERE json_extract(d.payload, '$.vehicle_id') = ?
                ORDER BY created_at, d.rowid
                """,
                (cutoff, vehicle_id),
            ).fetchall()
        return tuple(TicketHistoryEntry.model_validate(dict(row)) for row in rows)

    def list_tickets(self, vehicle_id: str | None = None) -> tuple[StoredTicket, ...]:
        sql = "SELECT ticket_id, draft_id, payload, created_by, created_at FROM tickets"
        if vehicle_id is not None:
            sql += " WHERE vehicle_id = ?"
        with self._database.connect() as conn:
            rows = conn.execute(
                sql + " ORDER BY created_at DESC, session_id",
                () if vehicle_id is None else (vehicle_id,),
            ).fetchall()
        return tuple(
            StoredTicket(
                ticket_id=ticket_id,
                draft_id=draft_id,
                payload=TicketRequest.model_validate_json(payload),
                created_by=created_by,
                created_at=created_at,
            )
            for ticket_id, draft_id, payload, created_by, created_at in rows
        )

    def vehicle_tickets(self) -> dict[str, VehicleTickets]:
        with self._database.connect(read_only=True) as conn:
            rows = conn.execute(
                """
                SELECT vehicle_id, ticket_id, created_at, session_id FROM tickets
                UNION ALL
                SELECT json_extract(payload, '$.vehicle_id'), NULL, created_at, session_id
                FROM ticket_drafts WHERE state = 'unknown'
                ORDER BY created_at DESC, session_id
                """
            ).fetchall()
        ids: defaultdict[str, list[str]] = defaultdict(list)
        unknown: set[str] = set()
        for vehicle_id, ticket_id, _, _ in rows:
            if ticket_id is None:
                unknown.add(vehicle_id)
            else:
                ids[vehicle_id].append(ticket_id)
        return {
            vehicle_id: VehicleTickets(
                ticket_ids=tuple(ids.get(vehicle_id, ())),
                needs_toir_check=vehicle_id in unknown,
            )
            for vehicle_id in ids.keys() | unknown
        }

    def list_cost_drafts(self) -> tuple[StoredDraft, ...]:
        with self._database.connect() as conn:
            self._recover_stale_sending(conn)
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                WITH current_drafts AS (
                    SELECT draft_id, ROW_NUMBER() OVER (
                        PARTITION BY session_id
                        ORDER BY (state IN ('sending', 'created', 'unknown')) DESC,
                            created_at DESC, rowid DESC
                    ) AS position
                    FROM ticket_drafts WHERE state != 'failed'
                )
                """
                + _DRAFT_SQL
                + """
                WHERE d.draft_id IN (SELECT draft_id FROM current_drafts WHERE position = 1)
                  AND json_array_length(d.payload, '$.spare_parts') > 0
                ORDER BY d.created_at DESC, d.rowid DESC
                """
            ).fetchall()
        return tuple(self._parse_draft(row) for row in rows)

    def find_part_drafts(self, designation: str) -> tuple[StoredDraft, ...]:
        with self._database.connect() as conn:
            conn.row_factory = sqlite3.Row
            conn.create_function("normalize_designation", 1, normalize_designation)
            rows = conn.execute(
                _DRAFT_SQL
                + """
                WHERE EXISTS (
                    SELECT 1 FROM json_each(d.payload, '$.spare_parts') AS part
                    WHERE normalize_designation(part.value) = :designation
                ) OR EXISTS (
                    SELECT 1 FROM json_each(d.parts, '$.items') AS part
                    WHERE normalize_designation(part.value ->> '$.designation') = :designation
                )
                ORDER BY d.created_at DESC, d.rowid DESC
                """,
                {"designation": normalize_designation(designation)},
            ).fetchall()
        return tuple(self._parse_draft(row) for row in rows)

    def list_audit(
        self,
        *,
        limit: int,
        offset: int = 0,
        vehicle_id: str | None = None,
        event: str | None = None,
    ) -> tuple[AuditEntry, ...]:
        filters: list[str] = []
        parameters: list[str | int] = []
        if vehicle_id is not None:
            filters.append("json_extract(a.details, '$.vehicle_id') = ?")
            parameters.append(vehicle_id)
        if event is not None:
            filters.append("a.event = ?")
            parameters.append(event)
        where = "WHERE " + " AND ".join(filters) if filters else ""
        with self._database.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT a.id, a.ts, a.login, a.event,
                    CASE WHEN t.ticket_id IS NULL THEN a.details
                         ELSE json_set(a.details, '$.ticket_id', t.ticket_id) END
                FROM audit_log AS a
                LEFT JOIN tickets AS t
                    ON a.event = 'agent_turn' AND t.draft_id = json_extract(a.details, '$.draft_id')
                {where}
                ORDER BY a.id DESC LIMIT ? OFFSET ?
                """,
                (*parameters, limit, offset),
            ).fetchall()
        return tuple(
            AuditEntry(
                id=entry_id,
                ts=ts,
                login=login,
                event=event,
                details=json.loads(details),
            )
            for entry_id, ts, login, event, details in rows
        )
