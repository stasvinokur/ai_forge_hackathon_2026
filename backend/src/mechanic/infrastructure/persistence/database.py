"""Подключения и последовательные миграции SQLite."""

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep

from pydantic import JsonValue

from mechanic.domain.rules.privacy import mask_sensitive_text

_BUSY_TIMEOUT_SECONDS = 5
_SIGNAL_ROWS = """
    SELECT a.id, a.ts, json_extract(a.details, '$.answer_status')
    FROM audit_log a
    WHERE a.event = 'agent_turn' {filter}
      AND json_extract(a.details, '$.answer_status') IN ('not_found', 'conflict', 'refused')
    UNION ALL
    SELECT a.id, a.ts, 'error' FROM audit_log a
    WHERE a.event = 'agent_turn' {filter} AND (
        json_extract(a.details, '$.interrupted') = 1
        OR json_extract(a.details, '$.error') IS NOT NULL
        OR json_extract(a.details, '$.model_failed') = 1
        OR json_extract(a.details, '$.answer_status') = 'error'
    )
    UNION ALL
    SELECT a.id, a.ts, 'inapplicable' FROM audit_log a
    WHERE a.event = 'agent_turn' {filter}
      AND json_extract(a.details, '$.refusal_reason') = 'inapplicable'
"""

# Номер версии соответствует позиции миграции, начиная с 1.
_MIGRATIONS = (
    (
        """
        CREATE TABLE users (
            login TEXT PRIMARY KEY NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('mechanic', 'chief')),
            password_hash TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE consents (
            login TEXT PRIMARY KEY NOT NULL REFERENCES users (login),
            accepted_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY,
            ts TEXT NOT NULL,
            login TEXT NOT NULL,
            event TEXT NOT NULL,
            details TEXT NOT NULL CHECK (json_valid(details))
        )
        """,
    ),
    (
        """
        ALTER TABLE users ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0
        CHECK (disabled IN (0, 1))
        """,
    ),
    (
        """
        CREATE TABLE chat_messages (
            id INTEGER PRIMARY KEY,
            audit_id INTEGER NOT NULL REFERENCES audit_log (id),
            vehicle_id TEXT NOT NULL,
            session_id TEXT,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL CHECK (json_valid(content)),
            UNIQUE (audit_id, role)
        )
        """,
        "CREATE INDEX chat_messages_vehicle ON chat_messages (vehicle_id, id)",
        """
        CREATE TABLE ticket_drafts (
            draft_id TEXT PRIMARY KEY NOT NULL,
            session_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK (
                state IN ('draft', 'approved', 'sending', 'created', 'failed', 'unknown')
            ),
            revision INTEGER NOT NULL CHECK (revision > 0),
            content_hash TEXT NOT NULL,
            payload TEXT NOT NULL CHECK (json_valid(payload)),
            evidence TEXT NOT NULL CHECK (json_valid(evidence)),
            inspection_confirmed INTEGER NOT NULL CHECK (inspection_confirmed IN (0, 1)),
            recommended_urgency TEXT NOT NULL,
            urgency_override TEXT,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL,
            message TEXT
        )
        """,
        """
        CREATE UNIQUE INDEX ticket_drafts_send_once ON ticket_drafts (session_id)
        WHERE state IN ('sending', 'created', 'failed', 'unknown')
        """,
        """
        CREATE TABLE tickets (
            session_id TEXT PRIMARY KEY NOT NULL,
            draft_id TEXT NOT NULL UNIQUE REFERENCES ticket_drafts (draft_id),
            ticket_id TEXT NOT NULL,
            vehicle_id TEXT NOT NULL,
            payload TEXT NOT NULL CHECK (json_valid(payload)),
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX tickets_vehicle ON tickets (vehicle_id, created_at)",
        """
        CREATE UNIQUE INDEX audit_inspection ON audit_log (
            json_extract(details, '$.vehicle_id'), json_extract(details, '$.session_id')
        ) WHERE event = 'inspection_confirmed'
        """,
    ),
    (
        "DROP INDEX ticket_drafts_send_once",
        """
        CREATE UNIQUE INDEX ticket_drafts_send_once ON ticket_drafts (session_id)
        WHERE state IN ('sending', 'created', 'unknown')
        """,
        "ALTER TABLE ticket_drafts ADD COLUMN sending_at TEXT",
        """
        UPDATE ticket_drafts AS d SET sending_at = COALESCE((
            SELECT a.ts FROM audit_log AS a
            WHERE a.event = 'ticket_sending'
              AND json_extract(a.details, '$.draft_id') = d.draft_id
            ORDER BY a.id DESC LIMIT 1
        ), d.created_at)
        WHERE d.state = 'sending'
        """,
    ),
    (
        """
        CREATE TABLE diagnosis_snapshots (
            vehicle_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            snapshot TEXT NOT NULL CHECK (json_valid(snapshot)),
            PRIMARY KEY (vehicle_id, session_id)
        )
        """,
    ),
    (
        """
        UPDATE audit_log
        SET details = json_set(details, '$.question', mask_question(details ->> '$.question'))
        WHERE event = 'agent_turn' AND json_type(details, '$.question') = 'text'
        """,
        """
        UPDATE chat_messages
        SET content = json_quote(mask_question(content ->> '$'))
        WHERE role = 'user' AND json_type(content) = 'text'
        """,
        """
        CREATE INDEX audit_vehicle ON audit_log (json_extract(details, '$.vehicle_id'), id)
        """,
        "CREATE INDEX audit_event ON audit_log (event, id)",
    ),
    (
        """
        ALTER TABLE ticket_drafts ADD COLUMN parts TEXT
        CHECK (parts IS NULL OR json_valid(parts))
        """,
    ),
    (
        """
        CREATE TABLE fleet_prices (
            designation TEXT PRIMARY KEY NOT NULL,
            price_rub REAL NOT NULL CHECK (price_rub > 0),
            supplier TEXT,
            source TEXT NOT NULL CHECK (source IN ('fleet', 'internet')),
            source_url TEXT,
            updated_by TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    ),
    (
        """
        CREATE TABLE question_quota (
            login TEXT NOT NULL REFERENCES users (login),
            day TEXT NOT NULL,
            count INTEGER NOT NULL CHECK (count > 0),
            PRIMARY KEY (login, day)
        )
        """,
    ),
    (
        """
        CREATE TABLE users_v10 (
            login TEXT PRIMARY KEY NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('mechanic', 'chief', 'admin')),
            password_hash TEXT NOT NULL,
            disabled INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1))
        )
        """,
        "INSERT INTO users_v10 SELECT login, role, password_hash, disabled FROM users",
        """
        CREATE TABLE consents_v10 (
            login TEXT PRIMARY KEY NOT NULL REFERENCES users_v10 (login),
            accepted_at TEXT NOT NULL
        )
        """,
        "INSERT INTO consents_v10 SELECT login, accepted_at FROM consents",
        """
        CREATE TABLE question_quota_v10 (
            login TEXT NOT NULL REFERENCES users_v10 (login),
            day TEXT NOT NULL,
            count INTEGER NOT NULL CHECK (count > 0),
            PRIMARY KEY (login, day)
        )
        """,
        "INSERT INTO question_quota_v10 SELECT login, day, count FROM question_quota",
        "DROP TABLE consents",
        "DROP TABLE question_quota",
        "DROP TABLE users",
        "ALTER TABLE users_v10 RENAME TO users",
        "ALTER TABLE consents_v10 RENAME TO consents",
        "ALTER TABLE question_quota_v10 RENAME TO question_quota",
        """
        CREATE TABLE agent_turn_traces (
            audit_id INTEGER PRIMARY KEY REFERENCES audit_log (id),
            trace TEXT NOT NULL CHECK (json_valid(trace))
        )
        """,
        """
        CREATE TABLE admin_signal_resolutions (
            audit_id INTEGER NOT NULL REFERENCES audit_log (id),
            type TEXT NOT NULL CHECK (
                type IN ('not_found', 'conflict', 'refused', 'error', 'inapplicable')
            ),
            login TEXT NOT NULL,
            resolved_at TEXT NOT NULL,
            note TEXT,
            PRIMARY KEY (audit_id, type)
        )
        """,
        """
        UPDATE audit_log AS a SET details = json_set(
            details, '$.answer_status', CASE
                WHEN json_extract(details, '$.interrupted') = 1 THEN 'error'
                ELSE COALESCE((
                SELECT COALESCE(
                    content ->> '$.status',
                    CASE
                        WHEN content ->> '$.refusal_reason' IN (
                            'unsupported_engine', 'different_engine', 'inapplicable'
                        ) THEN 'refused'
                        WHEN content ->> '$.refusal_reason' IS NOT NULL THEN 'not_found'
                        WHEN json_array_length(content, '$.norms_conflict') > 0 THEN 'conflict'
                        WHEN json_array_length(content, '$.citations') > 0 THEN 'answered'
                        ELSE 'partial'
                    END
                )
                FROM chat_messages WHERE audit_id = a.id AND role = 'assistant'
                ), 'error')
            END,
            '$.refusal_reason', (
                SELECT content ->> '$.refusal_reason'
                FROM chat_messages WHERE audit_id = a.id AND role = 'assistant'
            )
        ) WHERE event = 'agent_turn'
        """,
        """
        CREATE INDEX admin_requests_ts ON audit_log (event, ts DESC, id DESC)
        WHERE event = 'agent_turn'
        """,
        """
        CREATE INDEX admin_requests_login ON audit_log (event, login, ts DESC, id DESC)
        WHERE event = 'agent_turn'
        """,
        """
        CREATE INDEX admin_requests_vehicle ON audit_log (
            event, json_extract(details, '$.vehicle_id'), ts DESC, id DESC
        ) WHERE event = 'agent_turn'
        """,
        """
        CREATE INDEX admin_requests_status ON audit_log (
            event, json_extract(details, '$.answer_status'), ts DESC, id DESC
        ) WHERE event = 'agent_turn'
        """,
    ),
    (
        """
        ALTER TABLE chat_messages ADD COLUMN turn_kind TEXT NOT NULL DEFAULT 'exchange'
        CHECK (turn_kind IN ('exchange', 'resume'))
        """,
        """
        UPDATE chat_messages SET turn_kind = 'resume' WHERE audit_id IN (
            SELECT audit_id FROM chat_messages
            WHERE role = 'assistant' AND json_extract(content, '$.source') = 'vehicle_memory'
        )
        """,
        """
        CREATE INDEX chat_messages_content_vehicle ON chat_messages (vehicle_id, id)
        WHERE role = 'user' AND turn_kind = 'exchange'
        """,
        "CREATE INDEX ticket_drafts_vehicle ON ticket_drafts (json_extract(payload, '$.vehicle_id'))",
        """
        CREATE TABLE admin_signals (
            audit_id INTEGER NOT NULL REFERENCES audit_log (id),
            ts TEXT NOT NULL,
            type TEXT NOT NULL CHECK (
                type IN ('not_found', 'conflict', 'refused', 'error', 'inapplicable')
            ),
            PRIMARY KEY (audit_id, type)
        )
        """,
        "INSERT INTO admin_signals (audit_id, ts, type) " + _SIGNAL_ROWS.format(filter=""),
        "CREATE INDEX admin_signals_order ON admin_signals (ts DESC, audit_id DESC, type)",
        f"""
        CREATE TRIGGER admin_signals_from_turn AFTER INSERT ON audit_log
        WHEN NEW.event = 'agent_turn'
        BEGIN
            INSERT INTO admin_signals (audit_id, ts, type)
            {_SIGNAL_ROWS.format(filter="AND a.id = NEW.id")};
        END
        """,
    ),
    (
        """
        CREATE TABLE access_events (
            id INTEGER PRIMARY KEY,
            ts TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('api', 'page', 'login', 'login_failed', 'logout')),
            login TEXT,
            role TEXT CHECK (role IN ('mechanic', 'chief', 'admin')),
            method TEXT NOT NULL,
            path TEXT NOT NULL CHECK (length(path) <= 300),
            route TEXT,
            status INTEGER NOT NULL,
            duration_ms INTEGER NOT NULL,
            ip TEXT,
            user_agent TEXT NOT NULL CHECK (length(user_agent) <= 300),
            session_hash TEXT
        )
        """,
        "CREATE INDEX access_events_ts ON access_events (ts DESC, id DESC)",
        "CREATE INDEX access_events_login ON access_events (login, ts DESC, id DESC)",
    ),
)


def _enable_wal(conn: sqlite3.Connection) -> None:
    # Два процесса при первом запуске могут одновременно попытаться включить WAL.
    deadline = monotonic() + _BUSY_TIMEOUT_SECONDS
    while True:
        try:
            mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or monotonic() >= deadline:
                raise
            sleep(0.05)
        else:
            if mode != ("wal",):
                raise RuntimeError("Не удалось включить режим WAL в SQLite.")
            return


def append_audit(
    conn: sqlite3.Connection,
    ts: str,
    login: str,
    event: str,
    details: Mapping[str, JsonValue],
) -> int:
    (entry_id,) = conn.execute(
        "INSERT INTO audit_log (ts, login, event, details) VALUES (?, ?, ?, ?) RETURNING id",
        (ts, login, event, json.dumps(dict(details), ensure_ascii=False)),
    ).fetchone()
    return entry_id


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def connect(
        self, *, read_only: bool = False, timeout: float = _BUSY_TIMEOUT_SECONDS
    ) -> Iterator[sqlite3.Connection]:
        """Открывает подключение и фиксирует либо откатывает транзакцию при выходе."""
        target = (
            f"{self._path.absolute().as_uri()}?mode=ro" if read_only else self._path
        )
        with closing(
            sqlite3.connect(target, uri=read_only, timeout=timeout, autocommit=True)
        ) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL
            with conn:
                yield conn

    def initialize(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            _enable_wal(conn)
            conn.execute("BEGIN IMMEDIATE")
            current_version = conn.execute("PRAGMA user_version").fetchone()[0]
            if not 0 <= current_version <= len(_MIGRATIONS):
                raise RuntimeError("Версия схемы SQLite не поддерживается.")
            conn.create_function(
                "mask_question", 1, mask_sensitive_text, deterministic=True
            )
            for version, statements in enumerate(
                _MIGRATIONS[current_version:], current_version + 1
            ):
                for statement in statements:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {version}")

    def check_connection(self) -> None:
        # Проверка не должна создать пустую БД, если файл исчез.
        with self.connect(read_only=True, timeout=1) as conn:
            conn.execute("SELECT 1").fetchone()
            if conn.execute("PRAGMA user_version").fetchone() != (len(_MIGRATIONS),):
                raise RuntimeError("Схема SQLite не готова.")
