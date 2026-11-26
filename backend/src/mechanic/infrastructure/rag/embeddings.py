"""Клиент векторизации и формат сохранённого индекса."""

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path

import httpx
import numpy as np
from numpy.typing import NDArray
from pydantic_settings import SettingsConfigDict

from mechanic.infrastructure.settings import Settings

from .chunking import ChunkRecord

EMBEDDINGS_FILE = "embeddings.f16.npy"
EMBEDDING_IDS_FILE = "embedding_ids.json"


class EmbeddingSettings(Settings):
    """Настройки локальных команд без загрузки файла с секретами."""

    model_config = SettingsConfigDict(env_file=None)


class EmbeddingError(Exception):
    """Запрос к Ollama не вернул пригодные для поиска векторы."""


class EmbeddingIndexError(EmbeddingError):
    """Сохранённый векторный индекс не соответствует корпусу или модели."""


class OllamaEmbeddings:
    def __init__(self, client: httpx.AsyncClient, base_url: str, model: str) -> None:
        self._client = client
        self._url = f"{base_url.rstrip('/')}/api/embed"
        self.model = model

    async def embed(self, texts: Sequence[str]) -> NDArray[np.float32]:
        try:
            response = await self._client.post(
                self._url,
                json={"model": self.model, "input": list(texts), "truncate": False},
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            raise EmbeddingError(
                f"Ollama вернул HTTP {error.response.status_code}"
            ) from None
        except httpx.RequestError, httpx.InvalidURL:
            raise EmbeddingError("Ollama недоступен") from None

        try:
            vectors = np.asarray(response.json()["embeddings"], dtype=np.float32)
        except KeyError, TypeError, ValueError, OverflowError:
            raise EmbeddingError("Ollama вернул некорректные векторы") from None
        if (
            vectors.ndim != 2
            or vectors.shape[0] != len(texts)
            or vectors.shape[1] == 0
            or not np.isfinite(vectors).all()
            or not np.any(vectors, axis=1).all()
        ):
            raise EmbeddingError("Ollama вернул некорректные векторы")
        return vectors


def chunk_text_digest(chunks: Sequence[ChunkRecord]) -> str:
    digest = hashlib.sha256()
    for chunk in chunks:
        pair = (chunk["chunk_id"], chunk["search_text"])
        digest.update((json.dumps(pair, ensure_ascii=False) + "\n").encode("utf-8"))
    return digest.hexdigest()


def load_embeddings(
    index_dir: Path, *, chunks: Sequence[ChunkRecord], model: str
) -> tuple[dict[str, int], NDArray[np.float16]]:
    ids_path = index_dir / EMBEDDING_IDS_FILE
    vectors_path = index_dir / EMBEDDINGS_FILE
    try:
        with ids_path.open(encoding="utf-8") as file:
            manifest = json.load(file)
        ids: list[str] = manifest["chunk_ids"]
        if ids != [chunk["chunk_id"] for chunk in chunks]:
            raise ValueError(
                "порядок идентификаторов векторов расходится с индексом чанков"
            )
        if manifest["model"] != model:
            raise ValueError("модель векторного индекса не совпадает с настройками")
        if manifest["chunk_text_sha256"] != chunk_text_digest(chunks):
            raise ValueError("текст чанков изменился после построения векторов")
        with vectors_path.open("rb") as file:
            # Артефакты публикуются по отдельности. Сверяем, что они из одной сборки.
            if hashlib.file_digest(file, "sha256").hexdigest() != manifest["sha256"]:
                raise ValueError("контрольная сумма векторов не совпадает")
            file.seek(0)
            vectors = np.load(file, allow_pickle=False)
    except FileNotFoundError:
        if not ids_path.exists() and not vectors_path.exists():
            raise
        reason = "отсутствует один из файлов векторного индекса"
    except KeyError, TypeError, json.JSONDecodeError:
        reason = "некорректный манифест векторного индекса"
    except ValueError as error:
        reason = str(error)
    except OSError, EOFError:
        reason = "не удалось прочитать векторный индекс"
    else:
        if _valid_vectors(vectors, len(ids)):
            return {chunk_id: i for i, chunk_id in enumerate(ids)}, vectors
        reason = "некорректная матрица векторов"
    raise EmbeddingIndexError(f"{reason}. Запустите make index-embeddings.") from None


def _valid_vectors(vectors: object, count: int) -> bool:
    return (
        isinstance(vectors, np.ndarray)
        and vectors.dtype == np.float16
        and vectors.ndim == 2
        and vectors.shape[0] == count
        and vectors.shape[1] > 0
        and np.isfinite(vectors).all().item()
        and np.any(vectors, axis=1).all().item()
    )
