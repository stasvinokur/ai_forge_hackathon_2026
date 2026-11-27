"""Приём просмотров экранов браузера."""

import re
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from mechanic.application.ports import AccessLog
from mechanic.presentation.api.access_log import AccessAction
from mechanic.presentation.api.auth import AuthErrorResponse, CurrentUser

# Маршруты экранов из frontend/src/app/App.tsx. Catch-all только перенаправляет.
_SCREEN_PATH = re.compile(
    r"/(?:login|consent|mechanic(?:/[^/]+)?|fleet(?:/[^/]+)?|"
    r"admin(?:/summary|/access|/requests(?:/[^/]+)?)?)/?",
    re.IGNORECASE | re.ASCII,
)
_INVALID_ESCAPE = re.compile(r"%(?![a-fA-F0-9]{2})")


class PageviewRequest(BaseModel, extra="forbid"):
    path: str = Field(max_length=200)

    @field_validator("path")
    @classmethod
    def known_path(cls, path: str) -> str:
        if (
            _SCREEN_PATH.fullmatch(path)
            and not _INVALID_ESCAPE.search(path)
            and not any(char.isspace() for char in path)
        ):
            segments = unquote(path, errors="strict").strip("/").split("/")
            if (
                all(
                    segment not in {"", ".", ".."}
                    and all(
                        char.isprintable() and char not in "?#\\" for char in segment
                    )
                    for segment in segments
                )
                and "%2f" not in path.lower()
            ):
                return path
        raise ValueError("Неизвестный путь экрана.")


def _access_log(request: Request) -> AccessLog:
    store: AccessLog | None = getattr(request.app.state, "access_log", None)
    if store is None:
        raise HTTPException(503, "Журнал посещений временно недоступен.")
    return store


AccessJournal = Annotated[AccessLog, Depends(_access_log)]
router = APIRouter(prefix="/api/audit", tags=["Журнал посещений"])


@router.post(
    "/pageview",
    status_code=204,
    summary="Зафиксировать открытие экрана",
    responses={
        401: {"model": AuthErrorResponse, "description": "Требуется вход"},
        422: {"model": AuthErrorResponse, "description": "Некорректный путь экрана"},
    },
)
def pageview(body: PageviewRequest, request: Request, _user: CurrentUser) -> None:
    request.state.access_action = AccessAction("page", path=body.path)
