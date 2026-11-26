"""Подключения и последовательные миграции SQLite."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep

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


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Открывает подключение и фиксирует либо откатывает транзакцию при выходе."""
        with closing(
            sqlite3.connect(self._path, timeout=_BUSY_TIMEOUT_SECONDS, autocommit=True)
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
            for version, statements in enumerate(
                _MIGRATIONS[current_version:], current_version + 1
            ):
                for statement in statements:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {version}")
