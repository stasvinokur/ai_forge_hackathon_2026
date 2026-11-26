"""Реестр руководств и постраничный доступ к тексту из индекса."""

from collections import defaultdict
from pathlib import Path

import yaml
from pydantic import BaseModel, TypeAdapter

from mechanic.domain.models import Evidence, NonEmptyText
from mechanic.infrastructure.rag.chunking import applicable_engines, variant_note
from mechanic.infrastructure.rag.corpus import read_chunks


class _Manual(BaseModel):
    doc_id: NonEmptyText
    designation: NonEmptyText
    engines: tuple[NonEmptyText, ...]


class IndexedManualPages:
    def __init__(self, chunks_path: Path, manuals_path: Path) -> None:
        with manuals_path.open(encoding="utf-8") as file:
            manuals = TypeAdapter(tuple[_Manual, ...]).validate_python(
                yaml.safe_load(file)["manuals"]
            )
        registry = {manual.doc_id: manual for manual in manuals}
        by_engine: defaultdict[str, set[str]] = defaultdict(set)
        for manual in manuals:
            for engine in manual.engines:
                by_engine[engine].add(manual.doc_id)
        self.manuals_by_engine = {
            engine: frozenset(ids) for engine, ids in by_engine.items()
        }

        pages: defaultdict[tuple[str, int, str], list[Evidence]] = defaultdict(list)
        for chunk in read_chunks(chunks_path):
            manual = registry[chunk["doc_id"]]
            pdf_pages = tuple(dict.fromkeys(chunk["pdf_pages"]))
            engines = tuple(
                engine
                for engine in applicable_engines(chunk)
                if engine in manual.engines
            )
            for engine in engines:
                fragment = Evidence(
                    chunk_id=chunk["chunk_id"],
                    doc_id=manual.doc_id,
                    designation=manual.designation,
                    pdf_pages=pdf_pages,
                    engines=engines,
                    variant_note=variant_note(chunk, engine),
                    section=chunk["section_title"],
                    context=chunk["context"],
                    text=chunk["text"],
                )
                for page in pdf_pages:
                    pages[(manual.doc_id, page, engine)].append(fragment)
        self._pages = {key: tuple(evidence) for key, evidence in pages.items()}

    def read_page(
        self, doc_id: str, pdf_page: int, engine: str
    ) -> tuple[Evidence, ...]:
        return self._pages.get((doc_id, pdf_page, engine), ())
