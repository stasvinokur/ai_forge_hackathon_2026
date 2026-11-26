"""Поиск в применимых чанках и объединение лексического и векторного рангов."""

import logging
from collections import defaultdict
from collections.abc import Sequence
from itertools import islice
from pathlib import Path
from typing import TypedDict

import numpy as np
import yaml
from numpy.typing import NDArray
from pydantic import BaseModel, Field, TypeAdapter

from mechanic.domain.models import Evidence, NonEmptyText

from .bm25 import Bm25Index, normalized_tokens
from .chunking import ChunkRecord, applicable_engines, variant_note
from .corpus import read_chunks
from .embeddings import EmbeddingError, OllamaEmbeddings, load_embeddings

_LOG = logging.getLogger(__name__)
_RRF_CONSTANT = 60
_FUSION_GUARANTEE = (2, 5)  # Глубина каждого ранга и окно в объединённой выдаче.


class _Manual(TypedDict):
    doc_id: str
    designation: str


class _SynonymGroup(BaseModel):
    terms: list[NonEmptyText] = Field(min_length=1)
    add: list[NonEmptyText] = Field(min_length=1)


class _QuerySynonyms:
    def __init__(self, path: Path) -> None:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = []
        groups = TypeAdapter(list[_SynonymGroup]).validate_python(data)
        self._groups = [
            (
                {self._phrase(term) for term in group.terms},
                {self._phrase(term): term for term in group.add},
            )
            for group in groups
        ]
        self._max_length = max(
            (
                len(phrase)
                for triggers, additions in self._groups
                for phrase in triggers | additions.keys()
            ),
            default=0,
        )

    @staticmethod
    def _phrase(text: str) -> tuple[str, ...]:
        return tuple(normalized_tokens(text, keep_stopwords=True))

    def expand(self, query: str) -> str:
        if not self._groups:
            return query
        tokens = self._phrase(query)
        phrases = {
            tokens[start:end]
            for start in range(len(tokens))
            for end in range(start + 1, min(len(tokens), start + self._max_length) + 1)
        }
        additions = {
            phrase: term
            for triggers, terms in self._groups
            if triggers & phrases
            for phrase, term in terms.items()
            if phrase not in phrases
        }
        return " ".join((query, *additions.values()))


def _fuse(lexical: list[int], vector: list[int]) -> list[tuple[int, float]]:
    depth, window = _FUSION_GUARANTEE
    # read_chunks проверяет уникальность chunk_id. Индекс строки задаёт тот же чанк
    # в обоих рангах, включая совпадения среди гарантированных позиций.
    guaranteed = set(lexical[:depth]) | set(vector[:depth])
    scores: dict[int, float] = defaultdict(float)
    for ranking in (lexical, vector):
        for rank, index in enumerate(ranking, start=1):
            scores[index] += 1 / (_RRF_CONSTANT + rank)
    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    remaining = (index for index, _ in ranked if index not in guaranteed)
    top = guaranteed | set(islice(remaining, window - len(guaranteed)))
    return sorted(ranked, key=lambda item: item[0] not in top)


class HybridSearch:
    def __init__(
        self, index_dir: Path, manuals_path: Path, embedder: OllamaEmbeddings
    ) -> None:
        chunks = read_chunks(index_dir / "chunks.jsonl")
        self._chunk_count = len(chunks)
        with manuals_path.open(encoding="utf-8") as file:
            manuals: list[_Manual] = yaml.safe_load(file)["manuals"]
        self._designations = {
            manual["doc_id"]: manual["designation"] for manual in manuals
        }
        self._synonyms = _QuerySynonyms(manuals_path.with_name("query_synonyms.yaml"))
        self._by_engine: dict[str, list[ChunkRecord]] = defaultdict(list)
        for chunk in chunks:
            for engine in applicable_engines(chunk):
                self._by_engine[engine].append(chunk)
        self._lexical: dict[str, Bm25Index] = {}
        self._embedder = embedder
        self._vectors: NDArray[np.float16] | None = None
        self._embedding_rows: dict[str, int] = {}
        try:
            self._embedding_rows, self._vectors = load_embeddings(
                index_dir, chunks=chunks, model=embedder.model
            )
        except FileNotFoundError:
            _LOG.warning(
                "Векторный индекс отсутствует. Используется только BM25. "
                "Запустите make index-embeddings."
            )

    @property
    def chunk_count(self) -> int:
        return self._chunk_count

    async def _vector_rank(
        self, query: str, chunks: Sequence[ChunkRecord]
    ) -> list[tuple[int, float]]:
        if self._vectors is None:
            return []
        try:
            query_vector = (await self._embedder.embed([query]))[0]
            if query_vector.shape[0] != self._vectors.shape[1]:
                raise EmbeddingError(
                    "Размерности векторов запроса и индекса различаются"
                )
        except EmbeddingError as error:
            _LOG.warning("%s. Используется только BM25.", error)
            return []

        rows = [self._embedding_rows[chunk["chunk_id"]] for chunk in chunks]
        vectors = self._vectors[rows].astype(np.float32)
        # Нормы пересчитываются после загрузки float16, чтобы сохранить косинусную меру.
        similarities = (vectors @ query_vector) / (
            np.linalg.norm(vectors, axis=1) * np.linalg.norm(query_vector)
        )
        return [
            (index, float(similarities[index]))
            for index in np.argsort(-similarities, kind="stable").tolist()
        ]

    async def search(self, query: str, engine: str, k: int = 5) -> list[Evidence]:
        chunks = self._by_engine.get(engine)
        if not chunks or not query.strip() or k <= 0:
            return []
        if engine not in self._lexical:
            self._lexical[engine] = Bm25Index(
                [chunk["search_text"] for chunk in chunks]
            )
        expanded = self._synonyms.expand(query)
        lexical = self._lexical[engine].rank(expanded)
        vector = await self._vector_rank(expanded, chunks)
        bm25_scores = dict(lexical)
        cosine_scores = dict(vector)
        ranked = _fuse(list(bm25_scores), list(cosine_scores)) if vector else lexical

        return [
            self._evidence(
                chunks[index],
                engine,
                score,
                bm25_score=bm25_scores.get(index, 0.0),
                cosine_similarity=cosine_scores.get(index),
            )
            for index, score in ranked[:k]
        ]

    def _evidence(
        self,
        chunk: ChunkRecord,
        engine: str,
        score: float,
        *,
        bm25_score: float,
        cosine_similarity: float | None,
    ) -> Evidence:
        return Evidence(
            chunk_id=chunk["chunk_id"],
            doc_id=chunk["doc_id"],
            designation=self._designations[chunk["doc_id"]],
            pdf_pages=tuple(dict.fromkeys(chunk["pdf_pages"])),
            engines=applicable_engines(chunk),
            variant_note=variant_note(chunk, engine),
            section=chunk["section_title"],
            context=chunk["context"],
            text=chunk["text"],
            score=score,
            bm25_score=bm25_score,
            cosine_similarity=cosine_similarity,
        )
