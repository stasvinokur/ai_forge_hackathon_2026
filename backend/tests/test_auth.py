"""Проверки HTTP-границы авторизации и стартовой схемы SQLite."""

import json
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from secrets import token_urlsafe
from threading import Barrier

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from pydantic_settings import SettingsConfigDict

from mechanic import bootstrap
from mechanic.application.use_cases.auth import SESSION_TTL_SECONDS
from mechanic.bootstrap import build_app
from mechanic.domain.models import Role
from mechanic.infrastructure.auth.argon2 import Argon2Hasher
from mechanic.infrastructure.persistence import database as database_module
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.settings import Settings
from mechanic.presentation.api import rate_limit
from mechanic.presentation.api.auth import SESSION_COOKIE


class LocalSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)


@pytest.fixture
def config(
    tmp_path: Path, synthetic_index_dir: Path, synthetic_fleet_path: Path
) -> Settings:
    return LocalSettings(
        database_path=tmp_path / "var" / "auth.sqlite",
        index_dir=synthetic_index_dir,
        vehicles_path=synthetic_fleet_path,
        auth_secret=SecretStr(token_urlsafe(32)),
        mechanic_login="test-mechanic",
        mechanic_password=SecretStr(token_urlsafe(32)),
        chief_login="test-chief",
        chief_password=SecretStr(token_urlsafe(32)),
    )


@pytest.fixture
def app(config: Settings) -> FastAPI:
    return build_app(config)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as client:
        yield client


def _credentials(config: Settings, role: Role = Role.MECHANIC) -> dict[str, str]:
    if role is Role.CHIEF:
        login, password = config.chief_login, config.chief_password
    else:
        login, password = config.mechanic_login, config.mechanic_password
    assert login is not None and password is not None
    return {"login": login, "password": password.get_secret_value()}


def test_login_rate_limit_per_ip_and_window(
    client: TestClient, config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 1000.0
    monkeypatch.setattr(rate_limit, "monotonic", lambda: now)
    credentials = _credentials(config)
    invalid_credentials = credentials | {"password": token_urlsafe(32)}
    expected_error = {"detail": "Неверный логин или пароль."}

    for _ in range(4):
        response = client.post("/api/auth/login", json=invalid_credentials)
        assert response.status_code == 401
        assert response.json() == expected_error
        assert "set-cookie" not in response.headers

    response = client.post("/api/auth/login", json=credentials | {"login": "unknown"})
    assert response.status_code == 401
    assert response.json() == expected_error

    response = client.post(
        "/api/auth/login", json=credentials, headers={"X-Forwarded-For": "192.0.2.42"}
    )
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"

    # Второй клиент использует уже запущенное приложение с тем же ограничителем.
    other_client = TestClient(client.app, client=("192.0.2.42", 50000))
    try:
        assert other_client.post("/api/auth/login", json=credentials).status_code == 200
    finally:
        other_client.close()

    now = 1059.5
    assert (
        client.post("/api/auth/login", json=credentials).headers["Retry-After"] == "1"
    )
    now = 1060.0
    assert client.post("/api/auth/login", json=credentials).status_code == 200


@pytest.mark.parametrize(("scheme", "secure"), [("http", False), ("https", True)])
def test_cookie_session_and_logout(config: Settings, scheme: str, secure: bool) -> None:
    with TestClient(build_app(config), base_url=f"{scheme}://testserver") as client:
        same_site = {"Origin": f"{scheme}://testserver", "Sec-Fetch-Site": "same-origin"}
        assert client.get("/api/auth/me").status_code == 401

        response = client.post("/api/auth/login", json=_credentials(config), headers=same_site)
        assert response.status_code == 200
        assert response.json() == {
            "login": config.mechanic_login,
            "role": "mechanic",
            "consent_granted": False,
        }
        attributes = response.headers["Set-Cookie"].lower().split("; ")[1:]
        assert {"httponly", "samesite=strict", "max-age=43200", "path=/"} <= set(
            attributes
        )
        assert ("secure" in attributes) is secure
        assert response.headers["Cache-Control"] == "private, no-store"
        assert client.get("/api/auth/me").json() == response.json()

        token = client.cookies.get(SESSION_COOKIE)
        assert token is not None and config.auth_secret is not None
        claims = jwt.decode(
            token, config.auth_secret.get_secret_value(), algorithms=["HS256"]
        )
        assert claims["sub"] == config.mechanic_login
        assert claims["exp"] - claims["iat"] == SESSION_TTL_SECONDS

        logout = client.post("/api/auth/logout", headers=same_site)
        assert logout.status_code == 204
        assert "Max-Age=0" in logout.headers["Set-Cookie"]
        assert "SameSite=strict" in logout.headers["Set-Cookie"]
        assert client.get("/api/auth/me").status_code == 401
        assert client.post("/api/auth/logout").status_code == 204

    with Database(config.database_path).connect() as conn:
        events = conn.execute(
            "SELECT login, event FROM audit_log ORDER BY id"
        ).fetchall()
        assert events == [
            (config.mechanic_login, "login"),
            (config.mechanic_login, "logout"),
        ]


def test_expired_and_invalid_sessions(client: TestClient, config: Settings) -> None:
    assert config.auth_secret is not None
    now = datetime.now(UTC)
    claims = {
        "sub": config.mechanic_login,
        "iat": now - timedelta(hours=13),
        "exp": now,
    }
    expired = jwt.encode(
        claims, config.auth_secret.get_secret_value(), algorithm="HS256"
    )
    claims["exp"] = now + timedelta(hours=1)
    wrong_signature = jwt.encode(claims, token_urlsafe(32), algorithm="HS256")
    wrong_algorithm = jwt.encode(claims, token_urlsafe(64), algorithm="HS512")
    for token in (expired, wrong_signature, wrong_algorithm, token_urlsafe(32)):
        client.cookies.set(SESSION_COOKIE, token)
        assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize(
    ("role", "fleet_status"), [(Role.MECHANIC, 403), (Role.CHIEF, 200)]
)
def test_work_routes_require_consent_and_role(
    client: TestClient, config: Settings, role: Role, fleet_status: int
) -> None:
    assert client.get("/api/vehicles").status_code == 401
    assert client.post("/api/auth/consent", json={"accepted": True}).status_code == 401
    assert (
        client.post("/api/auth/login", json=_credentials(config, role)).status_code
        == 200
    )

    invalid_requests = (
        client.post("/api/auth/consent"),
        client.post(
            "/api/auth/consent",
            content="null",
            headers={"Content-Type": "application/json"},
        ),
        client.post("/api/auth/consent", json={"accepted": False}),
        client.post("/api/auth/consent", json={"accepted": "true"}),
    )
    assert all(response.status_code == 422 for response in invalid_requests)
    assert client.get("/api/auth/me").json()["consent_granted"] is False
    for route in ("/api/vehicles", "/api/fleet"):
        denied = client.get(route)
        assert denied.status_code == 403
        assert denied.json() == {"detail": "consent_required"}

    consent = client.post("/api/auth/consent", json={"accepted": True})
    assert consent.status_code == 200
    assert consent.json()["consent_granted"] is True
    assert client.post("/api/auth/consent", json={"accepted": True}).status_code == 200
    assert client.get("/api/auth/me").json()["consent_granted"] is True
    assert client.get("/api/vehicles").status_code == 200
    assert client.get("/api/fleet").status_code == fleet_status

    with Database(config.database_path).connect() as conn:
        [(login, accepted_at)] = conn.execute(
            "SELECT login, accepted_at FROM consents"
        ).fetchall()
        [audit] = conn.execute(
            "SELECT login, ts, details FROM audit_log WHERE event = 'consent_granted'"
        ).fetchall()
        assert login == consent.json()["login"]
        assert audit[:2] == (login, accepted_at)
        assert json.loads(audit[2]) == {}
        assert datetime.fromisoformat(accepted_at).tzinfo is not None


def test_consent_rolls_back_when_audit_write_fails(
    client: TestClient, config: Settings
) -> None:
    assert client.post("/api/auth/login", json=_credentials(config)).status_code == 200
    with Database(config.database_path).connect() as conn:
        conn.execute(
            """
            CREATE TRIGGER fail_consent_audit BEFORE INSERT ON audit_log
            WHEN NEW.event = 'consent_granted'
            BEGIN SELECT RAISE(ABORT, 'Ошибка записи аудита'); END;
            """
        )
    with pytest.raises(sqlite3.IntegrityError):
        client.post("/api/auth/consent", json={"accepted": True})
    assert client.get("/api/auth/me").json()["consent_granted"] is False


def test_seed_keeps_only_password_hashes_and_preserves_rows_on_restart(
    config: Settings,
) -> None:
    database = Database(config.database_path)
    user_rows_sql = "SELECT role, password_hash FROM users ORDER BY role"
    with TestClient(build_app(config)), database.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone() == ("wal",)
        assert conn.execute("PRAGMA user_version").fetchone() == (11,)
        assert conn.execute("PRAGMA foreign_keys").fetchone() == (1,)
        columns = conn.execute("PRAGMA table_info(users)").fetchall()
        assert {column[1] for column in columns} == {
            "login",
            "role",
            "password_hash",
            "disabled",
        }
        original_rows = conn.execute(user_rows_sql).fetchall()
        assert [role for role, _ in original_rows] == ["chief", "mechanic"]
        assert all(
            hash_value.startswith("$argon2id$") for _, hash_value in original_rows
        )

    with TestClient(build_app(config)), database.connect() as conn:
        assert conn.execute(user_rows_sql).fetchall() == original_rows
        assert (
            conn.execute(
                "SELECT 1 FROM audit_log WHERE event = 'password_rotated'"
            ).fetchone()
            is None
        )


def test_seed_rotates_password_and_disables_removed_login_on_restart(
    config: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(config.database_path)
    old_mechanic = _credentials(config)
    removed_chief = _credentials(config, Role.CHIEF)
    # Сначала запускаем исходную схему и сохраняем учётки без поля disabled.
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_MIGRATIONS", database_module._MIGRATIONS[:1])
        database.initialize()
    hasher = Argon2Hasher()
    old_hash = hasher.hash(old_mechanic["password"])
    with database.connect() as conn:
        conn.executemany(
            "INSERT INTO users (login, role, password_hash) VALUES (?, ?, ?)",
            [
                (old_mechanic["login"], Role.MECHANIC, old_hash),
                (
                    removed_chief["login"],
                    Role.CHIEF,
                    hasher.hash(removed_chief["password"]),
                ),
            ],
        )
    with TestClient(build_app(config)) as client:
        assert client.post("/api/auth/login", json=removed_chief).status_code == 200
        removed_token = client.cookies.get(SESSION_COOKIE)

    monkeypatch.setenv("MECHANIC_PASSWORD", token_urlsafe(32))
    updated = LocalSettings(
        database_path=config.database_path,
        auth_secret=config.auth_secret,
        mechanic_login=config.mechanic_login,
        chief_login="replacement-chief",
        chief_password=config.chief_password,
    )
    with TestClient(build_app(updated)) as client:
        assert removed_token is not None
        client.cookies.set(SESSION_COOKIE, removed_token)
        assert client.get("/api/auth/me").status_code == 401
        assert client.post("/api/auth/login", json=removed_chief).status_code == 401
        assert client.post("/api/auth/login", json=old_mechanic).status_code == 401
        assert (
            client.post("/api/auth/login", json=_credentials(updated)).status_code
            == 200
        )
        assert (
            client.post(
                "/api/auth/login", json=_credentials(updated, Role.CHIEF)
            ).status_code
            == 200
        )

    with TestClient(build_app(updated)), database.connect() as conn:
        (new_hash,) = conn.execute(
            "SELECT password_hash FROM users WHERE login = ?", (old_mechanic["login"],)
        ).fetchone()
        assert new_hash.startswith("$argon2id$") and new_hash != old_hash
        assert conn.execute(
            "SELECT disabled FROM users WHERE login = ?", (removed_chief["login"],)
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT login, details FROM audit_log WHERE event = 'password_rotated'"
        ).fetchall() == [(old_mechanic["login"], "{}")]


def test_concurrent_database_initialization(config: Settings) -> None:
    database = Database(config.database_path)
    workers = 8
    barrier = Barrier(workers)

    def initialize() -> None:
        barrier.wait()
        database.initialize()

    with ThreadPoolExecutor(max_workers=workers) as executor:
        startups = [executor.submit(initialize) for _ in range(workers)]
        for startup in startups:
            startup.result()

    with database.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (11,)


def test_seed_rolls_back_if_roles_share_login(config: Settings) -> None:
    config.chief_login = config.mechanic_login
    with (
        pytest.raises(ValueError, match="Логин уже закреплён за другой ролью."),
        TestClient(build_app(config)),
    ):
        pytest.fail("Приложение принимает один логин для двух ролей.")
    with Database(config.database_path).connect() as conn:
        assert conn.execute("SELECT login FROM users").fetchall() == []


def test_missing_config_skips_seed_and_disables_login(
    config: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    config.mechanic_password = None
    config.auth_secret = None
    with TestClient(build_app(config)) as client:
        assert (
            client.post(
                "/api/auth/login", json=_credentials(config, Role.CHIEF)
            ).status_code
            == 503
        )
    with Database(config.database_path).connect() as conn:
        assert conn.execute("SELECT role FROM users").fetchall() == [("chief",)]
    assert "пароль не задан" in caplog.text
    assert "AUTH_SECRET не задан" in caplog.text
    assert all(
        login not in caplog.text
        for login in (config.mechanic_login, config.chief_login)
        if login
    )


def test_login_validation_does_not_return_input(client: TestClient) -> None:
    response = client.post("/api/auth/login", json={"password": token_urlsafe(32)})
    assert response.status_code == 422
    assert response.json() == {"detail": "Некорректные данные запроса."}


def test_short_jwt_secret_prevents_startup_without_showing_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    short_secret = token_urlsafe(16)
    db_path = tmp_path / "auth.sqlite"
    monkeypatch.setattr(bootstrap, "Settings", LocalSettings)
    monkeypatch.setenv("AUTH_SECRET", short_secret)
    monkeypatch.setenv("DATABASE_PATH", str(db_path))

    with (
        pytest.raises(ValidationError, match="AUTH_SECRET") as raised,
        TestClient(build_app()),
    ):
        pytest.fail("Бэкенд запустился с коротким секретом JWT.")

    assert short_secret not in str(raised.value)
    assert short_secret not in repr(raised.value)
    assert not db_path.exists()


def test_jwt_secret_length_is_measured_in_utf8_bytes() -> None:
    config = LocalSettings(auth_secret=SecretStr("я" * 16))
    assert config.auth_secret is not None
    assert len(config.auth_secret.get_secret_value().encode("utf-8")) == 32
