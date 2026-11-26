"""Атомарный учёт вопросов и аудит отказов в SQLite."""

from datetime import datetime

from mechanic.infrastructure.persistence.database import Database, append_audit


class SQLiteQuestionQuota:
    def __init__(self, database: Database) -> None:
        self._database = database

    def try_consume(self, login: str, *, now: datetime, limit: int) -> bool:
        day = now.date().isoformat()
        with self._database.connect() as conn:
            row = conn.execute(
                """
                INSERT INTO question_quota (login, day, count) VALUES (?, ?, 1)
                ON CONFLICT (login, day) DO UPDATE SET count = count + 1
                WHERE count < ? RETURNING count
                """,
                (login, day, limit),
            ).fetchone()
            if row is not None:
                return True
            append_audit(
                conn,
                now.isoformat(),
                login,
                "question_quota_exceeded",
                {"day": day, "limit": limit},
            )
            return False
