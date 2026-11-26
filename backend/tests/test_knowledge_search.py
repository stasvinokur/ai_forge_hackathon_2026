import hashlib
import json
import logging
from pathlib import Path

import httpx
import numpy as np
import pytest

from mechanic.application.knowledge import KnowledgeSearchPort
from mechanic.infrastructure.manual_pages import IndexedManualPages
from mechanic.infrastructure.rag.bm25 import Bm25Index
from mechanic.infrastructure.rag.chunking import ChunkRecord
from mechanic.infrastructure.rag.embeddings import (
    EMBEDDING_IDS_FILE,
    EMBEDDINGS_FILE,
    EmbeddingIndexError,
    OllamaEmbeddings,
    chunk_text_digest,
    load_embeddings,
)
from mechanic.infrastructure.rag.hybrid import HybridSearch, _fuse, _QuerySynonyms

_YAMZ = "ЯМЗ-236М2"
_ZMZ = "ЗМЗ-5234.10"
_QUERY = "крышек коренных подшипников"
_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, Path, list[ChunkRecord]]:
    chunks: list[ChunkRecord] = []
    for doc, engine, page, text in (
        (
            "yamz236_rk",
            _YAMZ,
            286,
            "Крышки коренных подшипников. Крышки коренных подшипников.",
        ),
        ("zmz5234_rk", _ZMZ, 137, "Крышка коренного подшипника затягивается."),
        ("zmz5234_rk", _ZMZ, 138, "Подшипник заменяется."),
        ("zmz5234_rk", _ZMZ, 139, "Сборка коленчатого вала."),
    ):
        chunks.append(
            ChunkRecord(
                chunk_id=f"{doc}:{page}:01",
                doc_id=doc,
                engines=[engine],
                pdf_pages=[page, page],
                section_title="Приложение",
                module_code=None,
                variant_flags=[],
                context="Моменты затяжки",
                text=text,
                search_text=text,
            )
        )
    (tmp_path / "chunks.jsonl").write_text(
        "".join(json.dumps(chunk, ensure_ascii=False) + "\n" for chunk in chunks),
        encoding="utf-8",
    )
    manuals = tmp_path / "manuals.yaml"
    manuals.write_text(
        "manuals:\n"
        "  - {doc_id: yamz236_rk, designation: 236.01.01 РК}\n"
        "  - {doc_id: zmz5234_rk, designation: ЗМЗ-5234.10 РК}\n",
        encoding="utf-8",
    )
    # На вершине общего векторного ранга оказался бы чанк ЯМЗ.
    vectors = tmp_path / EMBEDDINGS_FILE
    np.save(
        vectors,
        np.array([[1, 0], [0.8, 0.6], [0.6, 0.8], [0.9, 0.4]], dtype=np.float16),
    )
    (tmp_path / EMBEDDING_IDS_FILE).write_text(
        json.dumps(
            {
                "chunk_ids": [chunk["chunk_id"] for chunk in chunks],
                "chunk_text_sha256": chunk_text_digest(chunks),
                "model": "bge-m3",
                "sha256": hashlib.sha256(vectors.read_bytes()).hexdigest(),
            }
        ),
        encoding="utf-8",
    )
    return tmp_path, manuals, chunks


def test_bm25_preserves_technical_tokens() -> None:
    index = Bm25Index(
        ["Болты 236–1000106, резьба М10×1,25", "Болт 236-1000107, резьба М10×1,5"]
    )
    assert [row for row, _ in index.rank("236-1000106")] == [0]
    assert [row for row, _ in index.rank("М10×1,5")] == [1]
    assert len(index.rank("болта")) == 2


def test_bm25_prefers_adjacent_terms() -> None:
    index = Bm25Index(
        ["Давление топлива и уровень масла", "Давление масла и уровень топлива"]
    )
    assert [row for row, _ in index.rank("давление масла")] == [1, 0]


@pytest.mark.parametrize(
    ("query", "suffix"),
    [
        ("Снимаем ИНЖЕКТОРЫ?", " форсунка"),
        ("На ЖЁСТКОЙ сцепке допускается буксировка?", " буксирование"),
        ("Как проверить форсунок?", " инжектор"),
        ("Заменить трос привода?", ""),
        ("Проверить давление масла", ""),
    ],
)
def test_synonyms_preserve_query_and_match_whole_phrases(
    query: str, suffix: str
) -> None:
    synonyms = _QuerySynonyms(_ROOT / "config/query_synonyms.yaml")
    assert synonyms.expand(query) == query + suffix


@pytest.mark.asyncio
async def test_both_retrievers_receive_expanded_query(
    corpus: tuple[Path, Path, list[ChunkRecord]],
) -> None:
    index, manuals, _ = corpus
    manuals.with_name("query_synonyms.yaml").write_text(
        "- terms: [опора]\n  add: [подшипник]\n", encoding="utf-8"
    )
    query = "Проверить опоры?"

    def handle(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["input"] == [f"{query} подшипник"]
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        search = HybridSearch(
            index, manuals, OllamaEmbeddings(client, "http://localhost:11434", "bge-m3")
        )
        hits = await search.search(query, _ZMZ)

    assert {hit.pdf_pages for hit in hits} == {(137,), (138,)}


@pytest.mark.parametrize(
    ("vector", "expected_top"),
    [
        ([8, 9, 2, 3, 4, 5, 6, 7], [2, 0, 8, 1, 9]),
        ([8, 0, 2, 3, 4, 5, 6, 7], [0, 2, 3, 8, 1]),
    ],
)
def test_fusion_guarantees_top_two_and_fills_remaining_slots_by_rrf(
    vector: list[int],
    expected_top: list[int],
) -> None:
    lexical = list(range(8))
    merged = [index for index, _ in _fuse(lexical, vector)]
    assert merged[:5] == expected_top
    assert set(merged) == set(lexical) | set(vector)
    assert len(merged) == len(set(merged))


@pytest.mark.asyncio
async def test_hybrid_ranks_only_chunks_of_selected_engine(
    corpus: tuple[Path, Path, list[ChunkRecord]],
) -> None:
    index, manuals, chunks = corpus

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/embed"
        assert json.loads(request.content) == {
            "model": "bge-m3",
            "input": [_QUERY],
            "truncate": False,
        }
        return httpx.Response(200, json={"embeddings": [[1, 0]]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        search: KnowledgeSearchPort = HybridSearch(
            index, manuals, OllamaEmbeddings(client, "http://localhost:11434", "bge-m3")
        )
        hits = await search.search(_QUERY, _ZMZ, k=5)
        assert await search.search(_QUERY, "неизвестный двигатель") == []

    assert [hit.pdf_pages for hit in hits] == [(137,), (138,), (139,)]
    assert {hit.doc_id for hit in hits} == {"zmz5234_rk"}
    assert hits[0].designation == "ЗМЗ-5234.10 РК"
    assert hits[0].context == "Моменты затяжки"
    assert hits[0].score == pytest.approx(1 / 61 + 1 / 62)
    assert hits[-1].score == pytest.approx(1 / 61)
    lexical = Bm25Index(
        [chunk["search_text"] for chunk in chunks if _ZMZ in chunk["engines"]]
    )
    lexical_scores = dict(lexical.rank(_QUERY))
    assert [hit.bm25_score for hit in hits] == [
        lexical_scores.get(index, 0.0) for index in range(3)
    ]
    assert [hit.cosine_similarity for hit in hits] == pytest.approx(
        [0.8, 0.6, 0.914], abs=0.001
    )


@pytest.mark.asyncio
async def test_ollama_unavailable_keeps_engine_specific_bm25_scores(
    corpus: tuple[Path, Path, list[ChunkRecord]], caplog: pytest.LogCaptureFixture
) -> None:
    index, manuals, chunks = corpus

    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Тестовый отказ в соединении", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        search = HybridSearch(
            index, manuals, OllamaEmbeddings(client, "http://localhost:11434", "bge-m3")
        )
        hits = await search.search(_QUERY, _ZMZ)

    lexical = Bm25Index(
        [chunk["search_text"] for chunk in chunks if _ZMZ in chunk["engines"]]
    )
    assert [hit.pdf_pages for hit in hits] == [(137,), (138,)]
    assert [hit.score for hit in hits] == [score for _, score in lexical.rank(_QUERY)]
    assert all(
        hit.cosine_similarity is None and hit.bm25_score == hit.score for hit in hits
    )
    assert any(
        record.levelno == logging.WARNING
        and "Ollama недоступен" in record.message
        and "только BM25" in record.message
        for record in caplog.records
    )


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("text", "текст чанков"),
        ("order", "порядок идентификаторов"),
        ("model", "модель"),
    ],
)
def test_embedding_manifest_rejects_stale_input(
    corpus: tuple[Path, Path, list[ChunkRecord]], change: str, reason: str
) -> None:
    index, _, chunks = corpus
    model = "bge-m3"
    if change == "text":
        chunks[0]["search_text"] += " Уточнённая редакция."
    elif change == "order":
        chunks.reverse()
    else:
        model = "другая-модель"
    with pytest.raises(EmbeddingIndexError, match=rf"{reason}.*make index-embeddings"):
        load_embeddings(index, chunks=chunks, model=model)


@pytest.mark.parametrize("hybrid", [False, True])
@pytest.mark.asyncio
async def test_real_variant_scope_in_both_rankers(hybrid: bool) -> None:
    index = _ROOT / "data/index"
    manuals = _ROOT / "config/manuals.yaml"
    matrix = np.load(index / EMBEDDINGS_FILE, allow_pickle=False)

    def handle(request: httpx.Request) -> httpx.Response:
        if not hybrid:
            return httpx.Response(503)
        return httpx.Response(200, json={"embeddings": [matrix[0].tolist()]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        search = HybridSearch(
            index, manuals, OllamaEmbeddings(client, "http://localhost:11434", "bge-m3")
        )
        yamz = {
            hit.chunk_id: hit
            for hit in await search.search(
                "ЯМЗ-238ВМ давление масла охлаждающая жидкость затягивать опоры",
                _YAMZ,
                k=1000,
            )
        }
        zmz = {
            hit.chunk_id: hit
            for hit in await search.search(
                "датчик воздуха аварийного давления масла", "ЗМЗ-40905.10", k=1000
            )
        }
        zmz04 = await search.search("ДМРВ расход воздуха", "ЗМЗ-40904.10", k=1000)
    assert "yamz236_re:019:03" not in yamz
    assert "yamz236_re:031:01" not in yamz
    assert "ЯМЗ-236М2" in (yamz["yamz236_re:020:01"].variant_note or "")
    assert "для шести цилиндров" in (yamz["yamz236_rk:248:01"].variant_note or "")
    assert "zmz409_rk:082:02" not in zmz
    assert "только на части" in (zmz["zmz409_rk:090:01"].variant_note or "")
    assert next(hit for hit in zmz04 if hit.chunk_id == "zmz409_rk:082:02").engines == (
        "ЗМЗ-40904.10",
    )


def test_read_page_keeps_the_same_variant_scope() -> None:
    pages = IndexedManualPages(
        _ROOT / "data/index/chunks.jsonl", _ROOT / "config/manuals.yaml"
    )
    assert not any(
        hit.chunk_id == "yamz236_re:019:03"
        for hit in pages.read_page("yamz236_re", 19, _YAMZ)
    )
    assert "только на части" in (
        pages.read_page("zmz409_rk", 90, "ЗМЗ-40905.10")[0].variant_note or ""
    )
