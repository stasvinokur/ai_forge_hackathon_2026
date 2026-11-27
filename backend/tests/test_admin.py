"""Проверки прав администратора, выборок журнала и обновления схемы."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient
from pydantic import JsonValue, SecretStr

from mechanic.bootstrap import build_app
from mechanic.domain.rules.privacy import JournalRedactor
from mechanic.infrastructure.persistence import database as database_module
from mechanic.infrastructure.persistence.admin import SQLiteAdminJournal
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.persistence.mechanic import SQLiteMechanicStore
from mechanic.infrastructure.settings import EnvironmentSettings, Settings


@pytest.fixture
def admin_settings(tmp_path: Path) -> Settings:
    return EnvironmentSettings(
        database_path=tmp_path / "journal.sqlite",
        index_dir=tmp_path / "no-index",
        auth_secret=SecretStr(token_urlsafe(32)),
        mechanic_login="mechanic-test",
        mechanic_password=SecretStr(token_urlsafe(32)),
        chief_login="chief-test",
        chief_password=SecretStr(token_urlsafe(32)),
        admin_login="admin-test",
        admin_password=SecretStr(token_urlsafe(32)),
    )


@pytest.fixture
def admin_client(admin_settings: Settings) -> Iterator[TestClient]:
    with TestClient(build_app(admin_settings)) as client:
        yield client


def _login(client: TestClient, login: str | None, password: SecretStr | None) -> None:
    assert login is not None and password is not None
    response = client.post(
        "/api/auth/login",
        json={"login": login, "password": password.get_secret_value()},
    )
    assert response.status_code == 200


def _consent(client: TestClient) -> None:
    assert client.post("/api/auth/consent", json={"accepted": True}).status_code == 200


def test_admin_endpoints_require_role_and_consent(
    admin_client: TestClient, admin_settings: Settings
) -> None:
    base = "/api/admin"
    endpoints = (
        ("GET", "/requests"),
        ("GET", "/requests/1"),
        ("GET", "/signals"),
        ("POST", "/signals/1:refused/resolve"),
        ("GET", "/summary"),
    )
    assert admin_client.get(base + "/requests").status_code == 401
    for login, password in (
        (admin_settings.mechanic_login, admin_settings.mechanic_password),
        (admin_settings.chief_login, admin_settings.chief_password),
    ):
        _login(admin_client, login, password)
        _consent(admin_client)
        for method, path in endpoints:
            response = admin_client.request(
                method, base + path, json={} if method == "POST" else None
            )
            assert response.status_code == 403
            assert response.headers["Cache-Control"] == "private, no-store"

    _login(admin_client, admin_settings.admin_login, admin_settings.admin_password)
    assert admin_client.get("/api/auth/me").json()["role"] == "admin"
    assert admin_client.get(base + "/requests").json() == {"detail": "consent_required"}
    _consent(admin_client)
    response = admin_client.get(base + "/requests")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    assert (
        admin_client.post(
            base + "/signals/1:refused/resolve",
            json={},
            headers={"Origin": "https://other.example"},
        ).status_code
        == 403
    )


def test_admin_filters_signal_resolution_and_summary(
    admin_client: TestClient,
    admin_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from mechanic.infrastructure.persistence import mechanic as mechanic_module

    store = SQLiteMechanicStore(Database(admin_settings.database_path))
    fixtures = (
        ("2026-11-26T23:59:59+00:00", "A", "mechanic-test", "answered", None, False),
        (
            "2026-11-27T00:00:00+00:00",
            "A",
            "mechanic-test",
            "not_found",
            "low_relevance",
            False,
        ),
        ("2026-11-27T10:00:00+00:00", "B", "chief-test", "conflict", None, False),
        (
            "2026-11-27T23:59:59.999999+00:00",
            "A",
            "mechanic-test",
            "refused",
            "inapplicable",
            False,
        ),
        ("2026-11-28T00:00:00+00:00", "A", "mechanic-test", None, None, True),
    )
    for ts, vehicle, login, status, refusal_reason, interrupted in fixtures:
        monkeypatch.setattr(mechanic_module, "_utc_now", lambda ts=ts: ts)
        answer: dict[str, JsonValue] | None = (
            {
                "status": status,
                "kind": "direct",
                "refusal_reason": refusal_reason,
                "sections": {"answer": "Текст ответа"},
                "citations": [],
            }
            if status
            else None
        )
        store.record_turn(
            login,
            vehicle,
            "S-001",
            "Вопрос от example@example.test",
            answer,
            {
                "garage_no": "Г-07",
                "engine_model": "ЯМЗ-236М2",
                "interrupted": interrupted,
                "round_count": 0,
                "tool_count": 0,
                "answer_kind": "direct" if answer else None,
            },
        )

    _login(admin_client, admin_settings.admin_login, admin_settings.admin_password)
    _consent(admin_client)
    base = "/api/admin"
    params = {
        "vehicle_id": "A",
        "login": "mechanic-test",
        "date_from": "2026-11-27",
        "date_to": "2026-11-27",
        "offset": 1,
        "limit": 1,
    }
    response = admin_client.get(base + "/requests", params=params)
    assert response.status_code == 200, response.text
    (item,) = response.json()
    assert item["status"] == "not_found"
    assert item["question"] == "Вопрос от [скрыто]"
    filtered = admin_client.get(
        base + "/requests", params={**params, "offset": 0, "status": "refused"}
    )
    assert [item["status"] for item in filtered.json()] == ["refused"]
    exact_time = admin_client.get(
        base + "/requests", params={"date_to": "2026-11-27T03:00:00+03:00"}
    )
    assert [item["status"] for item in exact_time.json()] == ["not_found", "answered"]
    assert (
        admin_client.get(
            base + "/requests", params={"date_to": "2026-11-27T00:00:00"}
        ).status_code
        == 422
    )
    detail = admin_client.get(f"{base}/requests/{item['id']}").json()
    assert detail["answer"]["sections"] == {"answer": "Текст ответа"}
    assert detail["rounds"] == [] and detail["events"] == []
    assert admin_client.get(base + "/requests/20000").status_code == 404
    assert admin_client.get(base + "/requests?limit=101").status_code == 422

    signals = admin_client.get(base + "/signals").json()
    assert {signal["type"] for signal in signals} == {
        "not_found",
        "conflict",
        "refused",
        "inapplicable",
        "error",
    }
    signal = next(entry for entry in signals if entry["type"] == "inapplicable")
    assert signal["engine_model"] == "ЯМЗ-236М2"
    assert signal["garage_no"] == "Г-07"
    path = f"{base}/signals/{signal['id']}/resolve"
    resolution = admin_client.post(
        path, json={"note": "Проверено. Пароль: example123"}
    ).json()
    assert resolution["login"] == admin_settings.admin_login
    assert resolution["note"] == "Проверено. Пароль: [скрыто]"
    assert admin_client.post(path, json={}).json() == resolution
    assert (
        admin_client.post(
            f"{base}/signals/{item['id']}:conflict/resolve", json={}
        ).status_code
        == 404
    )
    assert len(admin_client.get(base + "/signals?state=open").json()) == 4
    with TestClient(build_app(admin_settings)) as restarted:
        _login(restarted, admin_settings.admin_login, admin_settings.admin_password)
        assert (
            restarted.get(base + "/signals?state=resolved").json()[0]["resolution"]
            == resolution
        )

    summary = admin_client.get(
        base + "/summary?date_from=2026-11-27&date_to=2026-11-27"
    ).json()
    assert summary["counts"] == {
        "answered": 0,
        "partial": 0,
        "conflict": 1,
        "not_found": 1,
        "refused": 1,
        "error": 0,
    }
    assert summary["top_vehicles"][0] == {"key": "A", "requests": 2, "signals": 3}
    assert summary["top_mechanics"][0] == {
        "key": "mechanic-test",
        "requests": 2,
        "signals": 3,
    }


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/api/admin/requests/{request_id}"),
     ("post", "/api/admin/signals/{signal_id}/resolve")],
)
def test_admin_not_found_is_documented_in_both_schemas(method: str, path: str) -> None:
    checked_in = Path(__file__).resolve().parents[2] / "frontend/src/infrastructure/api/openapi.json"
    generated = json.loads(checked_in.read_text(encoding="utf-8"))
    for schema in (build_app().openapi(), generated):
        response = schema["paths"][path][method]["responses"].get("404")
        assert response and response["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/AuthErrorResponse"
        }


def test_signal_page_uses_sparse_index_after_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = 0

    def count_steps() -> int:
        nonlocal steps
        steps += 100
        return 0

    class ObservedDatabase(Database):
        @contextmanager
        def connect(
            self, *, read_only: bool = False, timeout: float = 5
        ) -> Iterator[sqlite3.Connection]:
            with super().connect(read_only=read_only, timeout=timeout) as conn:
                conn.set_progress_handler(count_steps, 100)
                yield conn

    database = ObservedDatabase(tmp_path / "signal-page.sqlite")
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_MIGRATIONS", database_module._MIGRATIONS[:10])
        database.initialize()
    with database.connect() as conn:
        conn.executemany(
            "INSERT INTO audit_log (ts, login, event, details) VALUES (?, 'worker', 'agent_turn', ?)",
            (
                ("2026-11-27T08:00:00+00:00", json.dumps({
                    "vehicle_id": "A", "answer_status": "conflict" if n % 1000 == 0 else "answered",
                    "model_failed": n == 0,
                }))
                for n in range(25_000)
            ),
        )
        conn.execute(
            """INSERT INTO admin_signal_resolutions (audit_id, type, login, resolved_at)
            VALUES (1, 'error', 'admin', '2026-11-27T09:00:00+00:00')"""
        )
    database.initialize()
    store = SQLiteMechanicStore(database)
    store.record_turn(
        "worker", "A", None, "Вопрос",
        {"status": "refused", "refusal_reason": "inapplicable", "sections": {}},
        {"model_failed": True},
    )

    journal = SQLiteAdminJournal(database, JournalRedactor(), None)
    steps = 0
    open_signals = journal.list_signals("open", offset=0, limit=30)
    assert [signal.id for signal in open_signals] == [
        "25001:error", "25001:inapplicable", "25001:refused",
        *(f"{n}:conflict" for n in range(24001, 0, -1000)),
    ]
    assert [item.id for item in journal.list_signals("resolved", offset=0, limit=30)] == [
        "1:error"
    ]
    assert steps < 5_000, steps


def test_migrate_v9_preserves_users_consent_quota_and_history(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database = Database(tmp_path / "v9.sqlite")
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_MIGRATIONS", database_module._MIGRATIONS[:9])
        database.initialize()
    with database.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (9,)
        conn.execute("INSERT INTO users VALUES ('worker', 'mechanic', 'hash', 1)")
        conn.execute(
            "INSERT INTO consents VALUES ('worker', '2026-11-27T12:00:00+00:00')"
        )
        conn.execute("INSERT INTO question_quota VALUES ('worker', '2026-11-27', 42)")
        conn.execute(
            "INSERT INTO audit_log VALUES (8, ?, 'worker', 'agent_turn', ?)",
            (
                "2026-11-27T13:00:00+00:00",
                json.dumps({"vehicle_id": "A", "question": "Вопрос"}),
            ),
        )
        conn.execute(
            "INSERT INTO chat_messages VALUES (9, 8, 'A', NULL, 'assistant', ?)",
            (json.dumps({"status": "conflict", "sections": {"answer": "Ответ"}}),),
        )
    database.initialize()
    with database.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (12,)
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute(
            "SELECT login, role, password_hash, disabled FROM users"
        ).fetchone() == ("worker", "mechanic", "hash", 1)
        assert conn.execute("SELECT login, accepted_at FROM consents").fetchone() == (
            "worker",
            "2026-11-27T12:00:00+00:00",
        )
        assert conn.execute(
            "SELECT login, day, count FROM question_quota"
        ).fetchone() == ("worker", "2026-11-27", 42)
        assert conn.execute(
            "SELECT details ->> '$.answer_status' FROM audit_log WHERE id = 8"
        ).fetchone() == ("conflict",)
        assert conn.execute(
            "SELECT content ->> '$.status' FROM chat_messages WHERE id = 9"
        ).fetchone() == ("conflict",)
        conn.execute("INSERT INTO users VALUES ('manager', 'admin', 'hash', 0)")
