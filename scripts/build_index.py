"""Построение индекса руководств."""

import asyncio
import hashlib
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import httpx
import numpy as np
import yaml
from fetch_manuals import OUTPUT_DIR as MANUALS_DIR
from fetch_manuals import load_manuals

from mechanic.infrastructure.rag.chunking import ChunkRecord, chunk_pages
from mechanic.infrastructure.rag.corpus import read_chunks
from mechanic.infrastructure.rag.embeddings import (
    EMBEDDING_IDS_FILE,
    EMBEDDINGS_FILE,
    EmbeddingError,
    OllamaEmbeddings,
    chunk_text_digest,
)
from mechanic.infrastructure.rag.page_cleanup import PageRecord
from mechanic.infrastructure.rag.pdf_pages import extract_pdf_pages
from mechanic.infrastructure.settings import EnvironmentSettings, Settings

EMBED_BATCH_SIZE = 16


def read_pages(path: Path, doc_ids: Iterable[str]) -> dict[str, list[PageRecord]]:
    pages: dict[str, list[PageRecord]] = {doc_id: [] for doc_id in doc_ids}
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            try:
                page: PageRecord = json.loads(line)
                if (
                    type(page["pdf_page"]) is not int
                    or not isinstance(page["text_clean"], str)
                    or not isinstance(page["module_code"], str | None)
                ):
                    raise TypeError
                pages[page["doc_id"]].append(page)
            except KeyError, TypeError, json.JSONDecodeError:
                raise ValueError(
                    f"некорректная запись в pages.jsonl, строка {line_number}"
                ) from None
    return pages


async def build_embeddings(settings: Settings) -> None:
    started = perf_counter()
    index = settings.index_dir
    chunks = read_chunks(index / "chunks.jsonl")
    batches = []
    async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
        embedder = OllamaEmbeddings(
            client, settings.embed_base_url, settings.embed_model
        )
        for offset in range(0, len(chunks), EMBED_BATCH_SIZE):
            batch = chunks[offset : offset + EMBED_BATCH_SIZE]
            vectors = await embedder.embed([chunk["search_text"] for chunk in batch])
            batches.append(vectors.astype(np.float16))
            print(f"Эмбеддинги: {offset + len(batch)}/{len(chunks)}", flush=True)

    with TemporaryDirectory(dir=index) as directory:
        candidate = Path(directory)
        vector_path = candidate / EMBEDDINGS_FILE
        ids_path = candidate / EMBEDDING_IDS_FILE
        np.save(vector_path, np.concatenate(batches), allow_pickle=False)
        with vector_path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        manifest = {
            "chunk_ids": [chunk["chunk_id"] for chunk in chunks],
            "chunk_text_sha256": chunk_text_digest(chunks),
            "model": embedder.model,
            "sha256": digest,
        }
        ids_path.write_text(
            json.dumps(manifest, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        vector_path.replace(index / vector_path.name)
        ids_path.replace(index / ids_path.name)
    print(f"Построено {len(chunks)} эмбеддингов за {perf_counter() - started:.1f} с.")


def main() -> int:
    if sys.argv[1:] == ["embeddings"]:
        try:
            asyncio.run(build_embeddings(EnvironmentSettings()))
        except (EmbeddingError, ValueError) as error:
            reason = str(error)
        except OSError:
            reason = "не удалось прочитать чанки или записать индекс"
        else:
            return 0
        print(f"Ошибка (эмбеддинги): {reason}", file=sys.stderr)
        return 1

    if sys.argv[1:] not in (["pages"], ["chunks"]):
        print(
            "Использование: python scripts/build_index.py {pages,chunks,embeddings}",
            file=sys.stderr,
        )
        return 2

    build_pages = sys.argv[1] == "pages"
    index_dir = EnvironmentSettings().index_dir
    pages_path = index_dir / "pages.jsonl"
    index = pages_path if build_pages else index_dir / "chunks.jsonl"
    unit = "стр." if build_pages else "чанков"
    context = "подготовка индекса"
    total = 0
    try:
        manuals = load_manuals()
        pages = (
            {}
            if build_pages
            else read_pages(pages_path, (manual["doc_id"] for manual in manuals))
        )
        index.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=index.parent) as directory:
            candidate = Path(directory) / index.name
            with candidate.open("w", encoding="utf-8", newline="\n") as file:
                for manual in manuals:
                    context = manual["doc_id"]
                    rows: Iterable[PageRecord | ChunkRecord]
                    if build_pages:
                        rows = extract_pdf_pages(
                            MANUALS_DIR / f"{context}.pdf", context, manual["pages"]
                        )
                    else:
                        if len(pages[context]) != manual["pages"]:
                            raise ValueError(
                                f"ожидалось {manual['pages']} стр., найдено {len(pages[context])}"
                            )
                        rows = chunk_pages(
                            pages[context],
                            doc_id=context,
                            engines=manual["engines"],
                            designation=manual["designation"],
                            page_count=manual["pages"],
                        )
                    count = 0
                    for row in rows:
                        file.write(json.dumps(row, ensure_ascii=False) + "\n")
                        count += 1
                    total += count
                    print(f"OK   {context} — {count} {unit}")
            context = "запись индекса"
            candidate.replace(index)
    except KeyError, TypeError, yaml.YAMLError:
        reason = "некорректный формат реестра руководств"
    except FileNotFoundError:
        reason = (
            "файл не найден, проверьте наличие руководств через make manuals"
            if build_pages
            else "файл не найден, проверьте реестр и запустите этап pages"
        )
    except OSError:
        reason = "не удалось прочитать или записать файл"
    except ValueError as error:
        reason = str(error)
    else:
        print(f"Всего {total} {unit} в {index}")
        return 0

    print(f"Ошибка ({context}): {reason}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
