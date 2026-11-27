"""Проверки журнала посещений, его API и доверия к прокси."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from typing import cast

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import SecretStr
from starlette.types import ASGIApp
from uvicorn._types import ASGI3Application
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from mechanic.application.access import AccessEvent, AccessEventData, AccessFilters
from mechanic.bootstrap import build_app
from mechanic.domain.models import Role
from mechanic.infrastructure.persistence import access as access_module
from mechanic.infrastructure.persistence import database as database_module
from mechanic.infrastructure.persistence.access import SQLiteAccessLog
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.settings import EnvironmentSettings
from mechanic.presentation.api.auth import SESSION_COOKIE

_UA = "Mozilla/5.0 (Windows NT 10.0) Chrome/130.0.0.0 Safari/537.36"
_PAGEVIEW = "/api/audit/pageview"
_EVENTS = "/api/admin/access"
_VISITS = "/api/admin/access/visits"


@pytest.fixture
def settings(tmp_path: Path) -> EnvironmentSettings:
    return EnvironmentSettings(
        database_path=tmp_path / "access.sqlite",
        index_dir=tmp_path / "no-index",
        auth_secret=SecretStr(token_urlsafe(32)),
        mechanic_login="mechanic-test",
        mechanic_password=SecretStr(token_urlsafe(32)),
        chief_login="chief-test",
        chief_password=SecretStr(token_urlsafe(32)),
        admin_login="admin-test",
        admin_password=SecretStr(token_urlsafe(32)),
        access_log_retention_days=7,
    )


@pytest.fixture
def client(settings: EnvironmentSettings) -> Iterator[TestClient]:
    with TestClient(build_app(settings), headers={"User-Agent": _UA}) as client:
        yield client


def _login(client: TestClient, settings: EnvironmentSettings, role: Role) -> str:
    login = getattr(settings, f"{role}_login")
    password: SecretStr = getattr(settings, f"{role}_password")
    response = client.post(
        "/api/auth/login",
        json={"login": login, "password": password.get_secret_value()},
    )
    assert response.status_code == 200
    return response.cookies[SESSION_COOKIE]


def _events(settings: EnvironmentSettings) -> tuple[AccessEvent, ...]:
    return SQLiteAccessLog(Database(settings.database_path), 7).list_events(
        AccessFilters(limit=200)
    )


def _event(ts: datetime) -> AccessEventData:
    return AccessEventData(
        ts=ts,
        kind="api",
        login=None,
        role=None,
        method="GET",
        path="/api/example",
        route=None,
        status=404,
        duration_ms=1,
        ip="192.0.2.1",
        user_agent="",
        session_hash=None,
    )


def test_migrate_existing_v11_to_v12(
    settings: EnvironmentSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(settings.database_path)
    with monkeypatch.context() as patch:
        patch.setattr(database_module, "_MIGRATIONS", database_module._MIGRATIONS[:11])
        database.initialize()
        with database.connect() as conn:
            assert conn.execute("PRAGMA user_version").fetchone() == (11,)
            row_id = database_module.append_audit(
                conn, "2026-11-27T10:00:00+00:00", "worker", "login", {}
            )
    database.initialize()
    database.initialize()
    with database.connect(read_only=True) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (12,)
        assert conn.execute(
            "SELECT login, event FROM audit_log WHERE id = ?", (row_id,)
        ).fetchone() == ("worker", "login")
        assert conn.execute("SELECT COUNT(*) FROM access_events").fetchone() == (0,)
        indexes = conn.execute("PRAGMA index_list(access_events)").fetchall()
        assert {row[1] for row in indexes} == {
            "access_events_ts",
            "access_events_login",
        }


def test_access_logs_requests_and_auth_without_credentials(
    client: TestClient, settings: EnvironmentSettings
) -> None:
    assert client.get("/api/health").status_code == 200
    client.get("/api/ready")
    assert _events(settings) == ()
    assert client.get("/api/auth/me?secret=private-query").status_code == 401
    unknown_login = "не\nиз\tвестный" + "я" * 70
    wrong_password = token_urlsafe(32)
    assert (
        client.post(
            "/api/auth/login", json={"login": unknown_login, "password": wrong_password}
        ).status_code
        == 401
    )
    token = _login(client, settings, Role.MECHANIC)
    assert (
        client.get(
            "/api/auth/me?secret=private-query", headers={"User-Agent": _UA + "a" * 300}
        ).status_code
        == 200
    )
    assert client.get("/api/" + "a" * 350).status_code == 404
    assert client.post("/api/auth/logout").status_code == 204

    events = _events(settings)
    login, failed = [item for item in events if item.route == "/api/auth/login"]
    assert (login.kind, login.login, login.method, login.status) == (
        "login",
        settings.mechanic_login,
        "POST",
        200,
    )
    assert failed.kind == "login_failed"
    (logout,) = [item for item in events if item.route == "/api/auth/logout"]
    assert logout.kind == "logout"
    assert (failed.login, failed.role, failed.status, failed.ip, failed.user_agent) == (
        ("неизвестный" + "я" * 70)[:64],
        None,
        401,
        "testclient",
        _UA,
    )
    user_event, anonymous = [item for item in events if item.path == "/api/auth/me"]
    assert (
        user_event.login,
        user_event.role,
        user_event.method,
        user_event.route,
        user_event.status,
    ) == (
        settings.mechanic_login,
        Role.MECHANIC,
        "GET",
        "/api/auth/me",
        200,
    )
    assert user_event.ts.utcoffset() == timedelta(0)
    assert user_event.duration_ms >= 0
    assert len(user_event.user_agent) == 300
    assert (
        anonymous.login is None
        and anonymous.role is None
        and anonymous.session_hash is None
    )
    assert anonymous.status == 401
    assert (
        next(item for item in events if item.status == 404).path
        == ("/api/" + "a" * 350)[:300]
    )
    expected_hash = sha256(token.encode()).hexdigest()[:16]
    assert all(
        item.session_hash == expected_hash
        for item in events
        if item.kind in {"login", "logout"}
    )
    assert {item.kind for item in events if item.session_hash == expected_hash} == {
        "api",
        "login",
        "logout",
    }
    with Database(settings.database_path).connect(read_only=True) as conn:
        for row in conn.execute("SELECT * FROM access_events"):
            for value in row:
                assert all(
                    secret not in str(value)
                    for secret in (token, wrong_password, "private-query")
                )


def test_pageview_requires_session_and_known_path(
    client: TestClient, settings: EnvironmentSettings
) -> None:
    assert client.post(_PAGEVIEW, json={"path": "/mechanic/1"}).status_code == 401
    _login(client, settings, Role.MECHANIC)
    for path in (
        "/consent",
        "/mechanic/%D0%90-1",
        "/fleet/costs",
        "/admin/requests/17",
        "/admin/access",
    ):
        assert client.post(_PAGEVIEW, json={"path": path}).status_code == 204
    for path in (
        "/unknown",
        "/mechanic/1?secret=yes",
        "/fleet/costs#part",
        "https://example.test/fleet",
        "//fleet",
        "/fleet/%2e%2e",
        "/fleet/%2Fescape",
        "/fleet/%FF",
        "/mechanic/" + "a" * 191,
    ):
        assert client.post(_PAGEVIEW, json={"path": path}).status_code == 422
    assert (
        client.post(
            _PAGEVIEW,
            json={"path": "/mechanic"},
            headers={"Origin": "https://other.example"},
        ).status_code
        == 403
    )
    assert client.post(_PAGEVIEW, content=b" " * (64 * 1024 + 1)).status_code == 413
    pages = [
        item for item in _events(settings) if item.route == _PAGEVIEW and item.status == 204
    ]
    assert [item.path for item in pages] == [
        "/admin/access",
        "/admin/requests/17",
        "/fleet/costs",
        "/mechanic/%D0%90-1",
        "/consent",
    ]
    assert all(
        item.kind == "page"
        and item.method == "POST"
        and item.login == settings.mechanic_login
        for item in pages
    )


def test_access_admin_filters_roles_and_visit_grouping(
    client: TestClient, settings: EnvironmentSettings
) -> None:
    assert client.get(_EVENTS).status_code == 401
    assert client.get(_VISITS).status_code == 401
    start = datetime.now(UTC)
    for role in (Role.MECHANIC, Role.CHIEF):
        _login(client, settings, role)
        assert (
            client.post("/api/auth/consent", json={"accepted": True}).status_code == 200
        )
        assert client.get(_EVENTS).status_code == 403
        assert client.get(_VISITS).status_code == 403
        if role == Role.MECHANIC:
            for number in range(21):
                assert (
                    client.post(
                        _PAGEVIEW, json={"path": f"/mechanic/{number}"}
                    ).status_code
                    == 204
                )
    _login(client, settings, Role.ADMIN)
    assert client.post("/api/auth/consent", json={"accepted": True}).status_code == 200

    filters = {
        "login": settings.mechanic_login or "",
        "kind": "page",
        "ip": "testclient",
        "from": start.astimezone(timezone(timedelta(hours=3))).isoformat(),
        "to": datetime.now(UTC).isoformat(),
        "limit": "2",
        "offset": "1",
    }
    feed = client.get(_EVENTS, params=filters)
    assert feed.status_code == 200
    assert [event["path"] for event in feed.json()] == ["/mechanic/19", "/mechanic/18"]
    mixed_feed = client.get(
        _EVENTS, params=filters | {"kind": ["login", "page"], "offset": "20"}
    )
    assert mixed_feed.status_code == 200
    assert [(event["kind"], event["path"]) for event in mixed_feed.json()] == [
        ("page", "/mechanic/0"),
        ("login", "/api/auth/login"),
    ]
    assert client.get(_EVENTS, params={"kind": ["page", "unknown"]}).status_code == 422
    assert (
        client.get(
            _EVENTS, params=filters | {"from": (start + timedelta(days=1)).isoformat()}
        ).json()
        == []
    )
    assert client.get(_EVENTS, params=filters | {"to": start.isoformat()}).json() == []
    assert client.get(_EVENTS, params={"limit": 201}).status_code == 422

    result = client.get(_VISITS, params=filters | {"offset": "0"})
    assert result.status_code == 200
    (visit,) = result.json()
    assert (
        visit["login"],
        visit["role"],
        visit["browser"],
        visit["os"],
        visit["ip"],
    ) == (
        settings.mechanic_login,
        "mechanic",
        "Chrome",
        "Windows",
        "testclient",
    )
    assert visit["event_count"] == 21
    assert visit["pages"] == [f"/mechanic/{number}" for number in range(1, 21)]
    assert datetime.fromisoformat(visit["first_at"]) < datetime.fromisoformat(
        visit["last_at"]
    )
    all_visits = client.get(_VISITS).json()
    (mechanic_visit,) = [
        item for item in all_visits if item["login"] == settings.mechanic_login
    ]
    assert mechanic_visit["event_count"] == 25
    (anonymous,) = [item for item in all_visits if item["login"] is None]
    assert anonymous["event_count"] == 2


def test_proxy_headers_use_only_the_frontend_caddy(
    settings: EnvironmentSettings,
) -> None:
    root = Path(__file__).resolve().parents[2]
    compose = yaml.safe_load((root / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    frontend_ip = services["frontend"]["networks"]["default"]["ipv4_address"]
    trusted = services["backend"]["environment"]["FORWARDED_ALLOW_IPS"]
    assert "--proxy-headers" in services["backend"]["command"]
    app = cast(
        ASGIApp,
        ProxyHeadersMiddleware(
            cast(ASGI3Application, build_app(settings)), trusted_hosts=trusted
        ),
    )
    for path, peer, forwarded, expected in (
        ("/api/trusted", frontend_ip, "198.51.100.13", "198.51.100.13"),
        ("/api/direct", "192.0.2.5", "203.0.113.13", "192.0.2.5"),
    ):
        with TestClient(app, client=(peer, 50000)) as client:
            assert (
                client.get(path, headers={"X-Forwarded-For": forwarded}).status_code
                == 404
            )
        assert _events(settings)[0].ip == expected


def test_retention_runs_on_start_and_at_most_hourly_on_write(
    settings: EnvironmentSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = 1000.0
    monkeypatch.setattr(access_module, "monotonic", lambda: clock)
    database = Database(settings.database_path)
    database.initialize()
    store = SQLiteAccessLog(database, 30)
    now = datetime.now(UTC)
    old = now - timedelta(days=8)
    store.record((_event(now), _event(old)))

    with TestClient(build_app(settings)) as client:
        assert [event.ts for event in _events(settings)] == [now]
        store.record((_event(old),))
        clock += 3599
        client.get("/api/auth/me")
        assert old in {event.ts for event in _events(settings)}
        clock += 1
        client.get("/api/auth/me")
        assert old not in {event.ts for event in _events(settings)}


def test_write_failure_leaves_http_response_intact(
    client: TestClient, settings: EnvironmentSettings, caplog: pytest.LogCaptureFixture
) -> None:
    with Database(settings.database_path).connect() as conn:
        conn.execute("DROP TABLE access_events")
    assert client.get("/api/auth/me").status_code == 401
    assert "Не удалось записать событие посещения" in caplog.text
