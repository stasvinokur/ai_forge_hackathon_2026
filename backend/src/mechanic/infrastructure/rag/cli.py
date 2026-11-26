"""Команда поиска по руководствам."""

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Never

import httpx
import yaml

from mechanic.domain.models import Evidence
from mechanic.infrastructure.settings import EnvironmentSettings

from .embeddings import EmbeddingIndexError, OllamaEmbeddings
from .hybrid import HybridSearch

_ROOT = Path(__file__).resolve().parents[5]


class _SearchParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        self.exit(
            2,
            f"Ошибка: укажите --engine и текст запроса. Справка: {self.prog} --help.\n",
        )


async def _search(query: str, engine: str) -> list[Evidence]:
    settings = EnvironmentSettings()
    async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
        embedder = OllamaEmbeddings(
            client, settings.embed_base_url, settings.embed_model
        )
        search = HybridSearch(
            settings.index_dir, _ROOT / "config/manuals.yaml", embedder
        )
        return await search.search(query, engine)


def main() -> int:
    parser = _SearchParser(description=__doc__, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="Показать справку.")
    parser.add_argument(
        "--engine", required=True, metavar="ДВИГАТЕЛЬ", help="Модель двигателя."
    )
    parser.add_argument(
        "query", metavar="ЗАПРОС", help="Текст для поиска по руководствам."
    )
    args = parser.parse_args()
    if not args.engine.strip() or not args.query.strip():
        parser.error("пустой двигатель или запрос")
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    logging.getLogger("bm25s").setLevel(logging.WARNING)
    try:
        results = asyncio.run(_search(args.query.strip(), args.engine.strip()))
    except EmbeddingIndexError as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    except FileNotFoundError:
        print("Ошибка: не найден индекс чанков или реестр руководств.", file=sys.stderr)
        return 1
    except OSError, KeyError, TypeError, ValueError, yaml.YAMLError:
        print(
            "Ошибка: не удалось прочитать чанки или реестр руководств.", file=sys.stderr
        )
        return 1

    if not results:
        print("По запросу для указанного двигателя ничего не найдено.")
    for rank, hit in enumerate(results, start=1):
        pages = ", ".join(map(str, hit.pdf_pages))
        score = f"{hit.score:.6f}" if hit.score is not None else "—"
        print(
            f"{rank}. {hit.designation} | PDF стр. {pages} | {hit.section or '—'} | оценка {score}"
        )
    return 0
