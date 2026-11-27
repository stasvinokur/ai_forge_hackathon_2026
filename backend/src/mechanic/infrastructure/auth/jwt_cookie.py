"""Подпись и проверка JWT для cookie-сессии."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from pydantic import SecretStr

from mechanic.application.use_cases.auth import SESSION_TTL_SECONDS


class JwtCookieIssuer:
    def __init__(self, secret: SecretStr) -> None:
        self._secret = secret

    def issue(self, login: str) -> str:
        issued_at = datetime.now(UTC)
        return jwt.encode(
            {
                "sub": login,
                "iat": issued_at,
                "exp": issued_at + timedelta(seconds=SESSION_TTL_SECONDS),
                "jti": uuid4().hex,
            },
            self._secret.get_secret_value(),
            algorithm="HS256",
        )

    def verify(self, token: str) -> str | None:
        try:
            claims = jwt.decode(
                token,
                self._secret.get_secret_value(),
                algorithms=["HS256"],
                options={"require": ["sub", "iat", "exp"]},
            )
        except jwt.InvalidTokenError:
            return None
        subject = claims["sub"]
        return subject if isinstance(subject, str) else None
