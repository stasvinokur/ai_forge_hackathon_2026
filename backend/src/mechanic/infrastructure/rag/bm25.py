"""Лексический поиск по техническому тексту на русском языке."""

import re
from collections.abc import Sequence
from functools import lru_cache
from itertools import pairwise

import bm25s
import pymorphy3
from bm25s.tokenization import STOPWORDS_RUSSIAN

_TOKEN = re.compile(r"[a-zа-яё0-9]+(?:[./·±×-][a-zа-яё0-9]+|(?<=\d),\d+)*")
_RUSSIAN_WORD = re.compile(r"[а-яё]+")
_DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−", "-"))
_STOPWORDS = frozenset(STOPWORDS_RUSSIAN) - {"без", "не", "нельзя", "только"}
_normal_forms = lru_cache(maxsize=32768)(pymorphy3.MorphAnalyzer().normal_forms)
_PHRASE_WEIGHT = 0.5


def normalized_tokens(text: str, *, keep_stopwords: bool = False) -> list[str]:
    terms: list[str] = []
    for token in _TOKEN.findall(text.casefold().translate(_DASHES)):
        if not keep_stopwords and token in _STOPWORDS:
            continue
        if _RUSSIAN_WORD.fullmatch(token):
            token = _normal_forms(token)[0].replace("ё", "е")
        terms.append(token)
    return terms


def _phrases(tokens: list[str]) -> list[str]:
    return [f"{left} {right}" for left, right in pairwise(tokens)]


class Bm25Index:
    def __init__(self, texts: Sequence[str]) -> None:
        self._index = bm25s.BM25()
        terms = [normalized_tokens(text) for text in texts]
        self._index.index(
            [tokens + _phrases(tokens) for tokens in terms], show_progress=False
        )

    def rank(self, query: str) -> list[tuple[int, float]]:
        tokens = normalized_tokens(query)
        if not tokens:
            return []
        scores = self._index.get_scores(list(dict.fromkeys(tokens)))
        if phrases := _phrases(tokens):
            # Соседние термины уточняют предмет запроса, например «давление масла».
            scores = scores + _PHRASE_WEIGHT * self._index.get_scores(
                list(dict.fromkeys(phrases))
            )
        matches = [
            (index, float(score)) for index, score in enumerate(scores) if score > 0
        ]
        return sorted(matches, key=lambda match: match[1], reverse=True)
