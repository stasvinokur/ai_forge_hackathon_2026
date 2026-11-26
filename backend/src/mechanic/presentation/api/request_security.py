"""Проверки запросов и правила кэширования для API."""

from starlette.datastructures import URL, Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

API_NO_STORE = "private, no-store"
_BODY_LIMIT = 64 * 1024
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def is_api_path(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


class ApiRequestSecurity:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_api_path(scope["path"]):
            await self._app(scope, receive, send)
            return

        async def send_with_cache(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                is_manual_png = (
                    scope["path"].startswith("/api/pages/")
                    and message["status"] == 200
                    and headers.get("content-type") == "image/png"
                )
                headers["Cache-Control"] = (
                    "private, max-age=300" if is_manual_png else API_NO_STORE
                )
            await send(message)

        headers = Headers(scope=scope)
        if scope["method"] not in _SAFE_METHODS and not self._origin_allowed(
            scope, headers
        ):
            await JSONResponse(
                {"detail": "Запрос с чужого сайта отклонён"}, status_code=403
            )(scope, receive, send_with_cache)
            return

        too_large = JSONResponse(
            {"detail": "Размер запроса превышает 64 КиБ."}, status_code=413
        )
        content_length = headers.get("content-length", "0")
        # Убираем начальные нули, чтобы сравнить и очень длинное значение без int().
        declared_size = content_length.lstrip("0") or "0"
        if declared_size.isdecimal() and (
            len(declared_size) > len(str(_BODY_LIMIT))
            or int(declared_size) > _BODY_LIMIT
        ):
            await too_large(scope, receive, send_with_cache)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > _BODY_LIMIT:
                await too_large(scope, receive, send_with_cache)
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        body_delivered = False

        async def receive_body() -> Message:
            nonlocal body_delivered
            if body_delivered:
                return await receive()
            body_delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        await self._app(scope, receive_body, send_with_cache)

    def _origin_allowed(self, scope: Scope, headers: Headers) -> bool:
        fetch_sites = headers.getlist("sec-fetch-site")
        if fetch_sites not in ([], ["same-origin"], ["none"]):
            return False
        origins = headers.getlist("origin")
        if not origins:
            return True
        if len(origins) != 1:
            return False
        url = URL(scope=scope)
        default_port = ":443" if url.scheme == "https" else ":80"
        authority = url.netloc.lower().removesuffix(default_port)
        own_origin = f"{url.scheme}://{authority}"
        return (
            origins[0] == own_origin or origins[0] in scope["app"].state.allowed_origins
        )
