"""Хранение пользователей, согласий и событий аудита в SQLite."""

import json
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

from pydantic import JsonValue, SecretStr

from mechanic.application.ports import PasswordHasher
from mechanic.domain.models import Role, User
from mechanic.infrastructure.persistence.database import Database


def _append_audit(
    conn: sqlite3.Connection,
    ts: str,
    login: str,
    event: str,
    details: Mapping[str, JsonValue],
) -> None:
    conn.execute(
        "INSERT INTO audit_log (ts, login, event, details) VALUES (?, ?, ?, ?)",
        (ts, login, event, json.dumps(dict(details), ensure_ascii=False)),
    )


class SQLiteAuthStore:
    def __init__(self, database: Database) -> None:
        self._database = database

    def seed_users(
        self, users: Sequence[tuple[User, SecretStr]], hasher: PasswordHasher
    ) -> None:
        with self._database.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            for user, password in users:
                existing = conn.execute(
                    "SELECT role, password_hash, disabled FROM users WHERE login = ?",
                    (user.login,),
                ).fetchone()
                secret = password.get_secret_value()
                if existing is None:
                    conn.execute(
                        "INSERT INTO users (login, role, password_hash) VALUES (?, ?, ?)",
                        (user.login, user.role, hasher.hash(secret)),
                    )
                    continue

                role, password_hash, disabled = existing
                if role != user.role:
                    raise ValueError("Логин уже закреплён за другой ролью.")
                if not hasher.verify(secret, password_hash):
                    conn.execute(
                        "UPDATE users SET password_hash = ?, disabled = 0 WHERE login = ?",
                        (hasher.hash(secret), user.login),
                    )
                    _append_audit(
                        conn,
                        datetime.now(UTC).isoformat(),
                        user.login,
                        "password_rotated",
                        {},
                    )
                elif disabled:
                    conn.execute(
                        "UPDATE users SET disabled = 0 WHERE login = ?", (user.login,)
                    )

            configured = {user.login for user, _ in users}
            active = {
                login
                for (login,) in conn.execute(
                    "SELECT login FROM users WHERE disabled = 0"
                )
            }
            conn.executemany(
                "UPDATE users SET disabled = 1 WHERE login = ?",
                ((login,) for login in active - configured),
            )

    def get(self, login: str) -> tuple[User, str] | None:
        with self._database.connect() as conn:
            row = conn.execute(
                "SELECT login, role, password_hash FROM users WHERE login = ? AND disabled = 0",
                (login,),
            ).fetchone()
        if row is None:
            return None
        return User(login=row[0], role=Role(row[1])), row[2]

    def has_consent(self, login: str) -> bool:
        with self._database.connect() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM consents WHERE login = ?", (login,)
                ).fetchone()
                is not None
            )

    def record_consent(self, login: str) -> None:
        ts = datetime.now(UTC).isoformat()
        with self._database.connect() as conn:
            inserted = conn.execute(
                "INSERT INTO consents (login, accepted_at) VALUES (?, ?) ON CONFLICT (login) DO NOTHING",
                (login, ts),
            )
            if inserted.rowcount == 1:
                _append_audit(conn, ts, login, "consent_granted", {})

    def append(self, login: str, event: str, details: Mapping[str, JsonValue]) -> None:
        with self._database.connect() as conn:
            _append_audit(conn, datetime.now(UTC).isoformat(), login, event, details)
