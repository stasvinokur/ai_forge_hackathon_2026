"""Хеширование и проверка паролей Argon2id."""

from secrets import token_hex

from pwdlib import PasswordHash


class Argon2Hasher:
    def __init__(self) -> None:
        self._hasher = PasswordHash.recommended()
        self._dummy_hash = self.hash(token_hex(32))

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify(self, password: str, password_hash: str | None) -> bool:
        # Выполняем такую же проверку, даже если логин неизвестен.
        matches = self._hasher.verify(password, password_hash or self._dummy_hash)
        return matches and password_hash is not None
