"""Запись метаданных HTTP-запроса и связанных событий посещения."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from time import perf_counter
from typing import cast

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from mechanic.application.access import AccessEventData, AccessKind
from mechanic.application.ports import AccessLog
from mechanic.application.use_cases.auth import AuthService
from mechanic.domain.models import User
from mechanic.presentation.api.request_security import is_api_path

logger = logging.getLogger(__name__)
_PROBES = {"/api/health", "/api/ready"}


def session_hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()[:16]


def resolve_user(request: Request, auth: AuthService, token: str | None) -> User | None:
    if not hasattr(request.state, "access_user"):
        request.state.access_user = auth.current_user(token)
    return cast(User | None, request.state.access_user)


@dataclass(frozen=True, slots=True)
class AccessAction:
    kind: AccessKind
    path: str | None = None
    login_attempt: str | None = None
    user: User | None = None
    session_hash: str | None = None

    def as_event(self, request_event: AccessEventData) -> AccessEventData:
        event = request_event.model_dump()
        event["kind"] = self.kind
        if self.path is not None:
            event["path"] = self.path
        if self.kind == "login_failed":
            event.update(login=self.login_attempt, role=None, session_hash=None)
        elif self.user is not None:
            event.update(login=self.user.login, role=self.user.role)
        if self.session_hash is not None:
            event["session_hash"] = self.session_hash
        return AccessEventData(**event)


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp, *, session_cookie: str) -> None:
        self._app = app
        self._session_cookie = session_cookie

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not is_api_path(scope["path"])
            or scope["path"].rstrip("/") in _PROBES
        ):
            await self._app(scope, receive, send)
            return
        request = Request(scope)
        store: AccessLog | None = getattr(request.app.state, "access_log", None)
        if store is None:
            await self._app(scope, receive, send)
            return

        ts = datetime.now(UTC)
        start = perf_counter()
        status: int | None = None

        async def track_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self._app(scope, receive, track_status)
        except Exception:
            if status is None:
                status = 500
            raise
        finally:
            try:
                await run_in_threadpool(
                    self._record,
                    request,
                    store,
                    ts,
                    status or 499,
                    round((perf_counter() - start) * 1000),
                )
            except Exception as error:  # noqa: BLE001 — запись не меняет результат запроса.
                logger.error(
                    "Не удалось записать событие посещения (%s).", type(error).__name__
                )

    def _record(
        self,
        request: Request,
        store: AccessLog,
        ts: datetime,
        status: int,
        duration_ms: int,
    ) -> None:
        token = request.cookies.get(self._session_cookie)
        auth: AuthService = request.app.state.auth
        user = resolve_user(request, auth, token)
        event = AccessEventData(
            ts=ts,
            kind="api",
            login=user.login if user else None,
            role=user.role if user else None,
            method=request.method,
            path=request.scope["path"][:300],
            route=getattr(request.scope.get("route"), "path", None),
            status=status,
            duration_ms=duration_ms,
            ip=request.client.host if request.client else None,
            user_agent=request.headers.get("user-agent", "")[:300],
            session_hash=session_hash(token) if user and token else None,
        )
        action: AccessAction | None = getattr(request.state, "access_action", None)
        store.record((action.as_event(event) if action else event,))
