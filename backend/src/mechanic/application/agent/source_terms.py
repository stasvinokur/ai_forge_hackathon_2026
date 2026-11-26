"""Сопоставление терминов узла с текстом руководства."""

import re

WORD = re.compile(r"[а-яёa-z]{3,}", re.IGNORECASE)


def term_keys(text: str) -> set[str]:
    return {word[:4] for word in WORD.findall(text.casefold().replace("ё", "е"))}
