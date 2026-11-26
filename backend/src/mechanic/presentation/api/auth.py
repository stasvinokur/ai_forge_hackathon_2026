"""HTTP-маршруты входа и зависимости для защищённых маршрутов."""

from collections.abc import Callable, Coroutine
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, Field, SecretStr, StrictBool

from mechanic.application.errors import AuthUnavailable, InvalidCredentials
from mechanic.application.use_cases.auth import SESSION_TTL_SECONDS, AuthService
from mechanic.domain.models import NonEmptyText, Role, User
from mechanic.presentation.api.rate_limit import LoginRateLimiter

SESSION_COOKIE = "mechanic_session"
CONSENT_TEXT = (
    "Система обрабатывает ваш логин и роль для входа и учёта действий. "
    "Вопросы к помощнику сохраняются в журнале и в истории машины. "
    "Журнал доступен главному механику, а история чата по машине — всей бригаде. "
    "Для работы в системе подтвердите согласие на обработку этих данных "
    "в соответствии с Федеральным законом № 152-ФЗ «О персональных данных»."
)


class LoginRequest(BaseModel):
    login: NonEmptyText
    password: Annotated[SecretStr, Field(min_length=1)]


class ConsentRequest(BaseModel, extra="forbid"):
    accepted: StrictBool


class AuthUser(User, frozen=True):
    consent_granted: bool


class AuthErrorResponse(BaseModel):
    detail: str


class AuthRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                # Стандартный ответ валидации может содержать исходное тело с паролем.
                raise HTTPException(422, "Некорректные данные запроса.") from None

        return handle


router = APIRouter(
    prefix="/api/auth",
    tags=["Вход и согласие"],
    route_class=AuthRoute,
    responses={
        422: {"model": AuthErrorResponse, "description": "Некорректные данные запроса"}
    },
)


def _get_auth(request: Request) -> AuthService:
    return cast(AuthService, request.app.state.auth)


Auth = Annotated[AuthService, Depends(_get_auth)]
SessionToken = Annotated[
    str | None, Depends(APIKeyCookie(name=SESSION_COOKIE, auto_error=False))
]


def current_user(token: SessionToken, auth: Auth) -> User:
    user = auth.current_user(token)
    if user is None:
        raise HTTPException(401, "Требуется вход в систему.")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def require_consent(user: CurrentUser, auth: Auth) -> User:
    if not auth.has_consent(user):
        raise HTTPException(403, "consent_required")
    return user


ConsentingUser = Annotated[User, Depends(require_consent)]


def require_role(role: Role) -> Callable[[User], User]:
    """Проверяет согласие и минимальную роль для рабочего маршрута."""

    def authorized_user(user: ConsentingUser) -> User:
        if user.role != role and user.role is not Role.CHIEF:
            raise HTTPException(403, "Недостаточно прав для выполнения операции.")
        return user

    return authorized_user


def _user_response(user: User, auth: AuthService, response: Response) -> AuthUser:
    response.headers["Cache-Control"] = "no-store"
    return AuthUser(
        login=user.login, role=user.role, consent_granted=auth.has_consent(user)
    )


@router.post("/login", summary="Войти")
def login(
    body: LoginRequest, request: Request, response: Response, auth: Auth
) -> AuthUser:
    limiter = cast(LoginRateLimiter, request.app.state.login_rate_limiter)
    ip = request.client.host if request.client else ""
    retry_after = limiter.retry_after(ip)
    if retry_after is not None:
        raise HTTPException(
            429,
            "Слишком много попыток входа.",
            headers={"Retry-After": str(retry_after)},
        )
    try:
        user, token = auth.login(body.login, body.password.get_secret_value())
    except InvalidCredentials:
        raise HTTPException(401, "Неверный логин или пароль.") from None
    except AuthUnavailable:
        raise HTTPException(503, "Вход в систему пока недоступен.") from None

    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return _user_response(user, auth, response)


@router.post("/logout", status_code=204, summary="Выйти")
def logout(
    token: SessionToken, request: Request, response: Response, auth: Auth
) -> None:
    auth.logout(token)
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    response.headers["Cache-Control"] = "no-store"


@router.get("/me", summary="Получить текущего пользователя")
def me(user: CurrentUser, response: Response, auth: Auth) -> AuthUser:
    return _user_response(user, auth, response)


@router.post(
    "/consent",
    summary="Зафиксировать согласие на обработку данных",
    description=CONSENT_TEXT,
)
def consent(
    body: ConsentRequest,
    user: CurrentUser,
    response: Response,
    auth: Auth,
) -> AuthUser:
    if not body.accepted:
        raise HTTPException(422, "Для сохранения необходимо подтвердить согласие.")
    auth.record_consent(user)
    return _user_response(user, auth, response)
