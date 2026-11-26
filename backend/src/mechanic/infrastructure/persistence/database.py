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
