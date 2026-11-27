"""Сценарии входа, выхода и согласия на обработку данных."""

from mechanic.application.errors import AuthUnavailable, InvalidCredentials
from mechanic.application.ports import AuditLog, PasswordHasher, TokenIssuer, UserRepo
from mechanic.domain.models import User

SESSION_TTL_SECONDS = 12 * 60 * 60


class AuthService:
    def __init__(
        self,
        users: UserRepo,
        passwords: PasswordHasher,
        tokens: TokenIssuer | None,
        audit: AuditLog,
    ) -> None:
        self._users = users
        self._passwords = passwords
        self._tokens = tokens
        self._audit = audit

    def login(self, login: str, password: str) -> tuple[User, str]:
        if self._tokens is None:
            raise AuthUnavailable
        credentials = self._users.get(login)
        password_hash = credentials[1] if credentials else None
        if not self._passwords.verify(password, password_hash) or credentials is None:
            raise InvalidCredentials

        user, _ = credentials
        token = self._tokens.issue(user.login)
        self._audit.append(user.login, "login", {})
        return user, token

    def current_user(self, token: str | None) -> User | None:
        if not token or self._tokens is None:
            return None
        login = self._tokens.verify(token)
        credentials = self._users.get(login) if login else None
        return credentials[0] if credentials else None

    def logout(self, token: str | None) -> User | None:
        user = self.current_user(token)
        if user is not None:
            self._audit.append(user.login, "logout", {})
        return user

    def has_consent(self, user: User) -> bool:
        return self._users.has_consent(user.login)

    def record_consent(self, user: User) -> None:
        self._users.record_consent(user.login)
