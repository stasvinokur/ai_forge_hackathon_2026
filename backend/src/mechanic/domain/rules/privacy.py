"""Маскирование чувствительных значений в текстах переписки."""

import re
from collections.abc import Iterable

from pydantic import JsonValue

_MASK = "[скрыто]"
_LABELED_VALUE = re.compile(
    r"(?P<label>\b(?:api[_ -]?key|auth[_ -]?secret|access[_ -]?token|token|"
    r"password|токен|пароль|ключ\s+(?:api|доступа))\s*[:=]\s*(?:bearer\s+)?"
    r"|\b(?:паспорт(?:а)?|снилс|инн|полис(?:а)?|"
    r"(?:номер|серия)\s+(?:документа|удостоверения|паспорта|полиса))"
    r"(?:\s*[:№=]\s*|\s+)(?=[\"']?[\w-]*\d))"
    r"(?:\"[^\"\r\n]+\"|'[^'\r\n]+'|[\w+/=-]+(?:\.[\w+/=-]+)*"
    r"(?:[ \u00a0-]+[0-9]+)*)",
    re.IGNORECASE,
)
_SENSITIVE = re.compile(
    r"\b[\w.%+\-]+@[\w.-]+\.[^\W\d_]{2,}\b"
    r"|\b(?:sk[-_][\w-]{12,}|gh[pousr]_[\w-]{12,}|github_pat_[\w-]{12,}"
    r"|xox[baprs]-[\w-]{12,}|AIza[\w-]{12,}|AKIA[A-Z0-9]{16}"
    r"|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+)\b"
    r"|(?<!\w)(?:(?:\+\d{1,3}|[78])[ \u00a0.-]*)?"
    r"(?:\(\d{3}\)[ \u00a0.-]*|\d{3}[ \u00a0.-]+)"
    r"\d{3}[ \u00a0.-]*\d{2}[ \u00a0.-]*\d{2}(?!\w|[-‐‑–—][a-zа-яёА-ЯЁA-Z])"
    r"|(?<!\w)\+\d(?:[ \u00a0-]?\d){9,14}(?!\w)"
    r"|(?<![\w-])\d{4}(?:[ \u00a0-]\d{4}){2}[ \u00a0-]\d{1,4}(?:[ \u00a0-]\d{1,3})?(?!\w)"
    r"|(?<![\w-])\d{4}[ \u00a0-]\d{6}[ \u00a0-]\d{5}(?!\w)"
    r"|(?<!\w)(?:\d{4}|\d{2}[ \u00a0]\d{2})[ \u00a0]\d{6}(?!\w)"
    r"|(?<!\w)\d{3}-\d{3}-\d{3}[ \u00a0-]\d{2}(?!\w)"
    r"|(?<![\w+])\d{10,19}(?!\w)",
)


def mask_sensitive_text(text: str) -> str:
    labeled = _LABELED_VALUE.sub(r"\g<label>" + _MASK, text)
    return _SENSITIVE.sub(_MASK, labeled)


_SECRET_KEY = re.compile(
    r"(?:^|_)(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|пароль|токен)(?:$|_)",
    re.IGNORECASE,
)
_JSON_CREDENTIAL = re.compile(
    r"""(?P<label>["'](?:[\w-]+[_-])?(?:password|passwd|token|secret|api[_-]?key|authorization|cookie|пароль|токен)["']\s*:\s*)(?:"(?:[^"\\]|\\.)*"|'[^']*')""",
    re.IGNORECASE,
)
_BEARER = re.compile(r"\bBearer\s+[\w./+=-]+", re.IGNORECASE)


class JournalRedactor:
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        variants = {secret for secret in secrets if secret}
        self._secrets = (
            re.compile(
                "|".join(
                    re.escape(value)
                    for value in sorted(variants, key=len, reverse=True)
                )
            )
            if variants
            else None
        )

    def text(self, text: str) -> str:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
        if self._secrets is not None:
            text = self._secrets.sub(_MASK, text)
        text = _JSON_CREDENTIAL.sub(r'\g<label>"[скрыто]"', text)
        return mask_sensitive_text(_BEARER.sub("Bearer " + _MASK, text))

    def value(self, value: JsonValue) -> JsonValue:
        if isinstance(value, dict):
            return {
                (
                    self._secrets.sub(_MASK, key) if self._secrets is not None else key
                ): _MASK
                if _SECRET_KEY.search(key.replace("-", "_"))
                else self.value(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self.value(item) for item in value]
        return self.text(value) if isinstance(value, str) else value
