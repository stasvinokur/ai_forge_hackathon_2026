"""Загрузка чанков индекса руководств."""

import json
from pathlib import Path

from .chunking import ChunkRecord


def read_chunks(path: Path) -> list[ChunkRecord]:
    chunks: list[ChunkRecord] = []
    ids: set[str] = set()
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            try:
                chunk: ChunkRecord = json.loads(line)
                chunk_id = chunk["chunk_id"]
                if chunk_id in ids or not chunk["search_text"].strip():
                    raise ValueError
                ids.add(chunk_id)
            except AttributeError, KeyError, TypeError, ValueError:
                raise ValueError(
                    f"некорректная запись в {path.name}, строка {line_number}"
                ) from None
            chunks.append(chunk)
    if not chunks:
        raise ValueError(f"в {path.name} нет чанков")
    return chunks
