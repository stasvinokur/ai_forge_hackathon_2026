import json
from collections import defaultdict
from pathlib import Path

import pytest
import yaml

from mechanic.infrastructure.rag.chunking import ChunkRecord, chunk_pages
from mechanic.infrastructure.rag.page_cleanup import PageRecord

ROOT = Path(__file__).resolve().parents[2]


def page(
    number: int, text: str, doc_id: str = "test_manual", module: str | None = None
) -> PageRecord:
    return {
        "doc_id": doc_id,
        "pdf_page": number,
        "printed_page": str(number - 1),
        "module_code": module,
        "text_raw": f"{text}\nНапечатанная страница {number - 1}",
        "text_clean": text,
        "has_text": True,
    }


def test_numbered_section_context_and_overlap_only_within_page() -> None:
    first = ("Первый абзац. " * 80).strip()
    second = ("Второй абзац. " * 80).strip()
    third = ("Следующий абзац. " * 110).strip()
    pages = [
        page(8, f"5.2 Установка деталей\n{first}\n\n5.2.9 {second}\n\n{third}"),
        page(9, "Продолжение установки."),
        page(10, "Приложение А\nСправочные материалы."),
    ]
    chunks = list(
        chunk_pages(
            pages,
            doc_id="test_manual",
            engines=["Д-1"],
            designation="Д-1 РК",
            page_count=10,
        )
    )
    before, after, continuation, appendix = chunks
    overlap = f"5.2.9 {second}"
    assert before["text"].endswith(overlap)
    assert after["text"].startswith(overlap)
    assert before["pdf_pages"] == [8, 8]
    assert after["pdf_pages"] == [8, 8]
    assert continuation["pdf_pages"] == [9, 9]
    assert continuation["text"] == pages[1]["text_clean"]
    assert continuation["context"] == "5.2 Установка деталей"
    assert after["search_text"].startswith("Д-1 · Д-1 РК · 5.2 Установка деталей\n")
    assert appendix["section_title"] == "Приложение А"
    assert all("Напечатанная страница" not in chunk["text"] for chunk in chunks)


def test_table_continuation_and_note_keep_context_within_module() -> None:
    first_module = "536-20-050020-050"
    other_module = "536-20-050020-120"
    pages = [
        page(
            10,
            "Моменты затяжки\nМоменты затяжки\nТаблица А.1\n"
            "Резьбовое соединение\nМомент затяжки\nН·м\n" + "123\n" * 600,
            module=first_module,
        ),
        page(11, "Продолжение таблицы А.1\n" + "456\n" * 600, module=first_module),
        page(
            12, "Примечание: значение применяется после осмотра.", module=first_module
        ),
        page(13, "Примечание: другой модуль.", module=other_module),
    ]
    title, table, continuation, note, other = chunk_pages(
        pages,
        doc_id="test_manual",
        engines=["Д-1"],
        designation="Д-1 РК",
        page_count=13,
    )
    assert title["text"] == "Моменты затяжки\nМоменты затяжки"
    context = "Моменты затяжки\nРезьбовое соединение\nМомент затяжки\nН·м"
    for chunk, number in zip((table, continuation, note), (10, 11, 12), strict=True):
        assert chunk["pdf_pages"] == [number, number]
        assert chunk["module_code"] == first_module
        assert chunk["context"] == context
        assert context in chunk["search_text"]
    assert continuation["text"] == pages[1]["text_clean"].strip()
    assert note["text"] == pages[2]["text_clean"]
    assert other["module_code"] == other_module
    assert other["pdf_pages"] == [13, 13]
    assert "Н·м" not in other["context"]


def test_oversized_table_splits_on_rows_with_header_in_each_search_text() -> None:
    rows = [f"Болт номер {number:03d} · 120…150 (12…15)" for number in range(350)]
    heading = "Приложение А"
    header = "Резьбовое соединение\nМомент затяжки\nН·м (кгс·м)"
    source = "\n".join((heading, header, *rows))
    [title, *table] = chunk_pages(
        [page(1, source)],
        doc_id="test_manual",
        engines=["Д-1"],
        designation="Д-1 РК",
        page_count=1,
    )
    assert len(table) > 1
    assert "\n".join(chunk["text"] for chunk in (title, *table)) == source
    for chunk in table:
        assert chunk["pdf_pages"] == [1, 1]
        assert len(chunk["search_text"]) <= 4800
        assert chunk["context"] == f"{heading}\n{header}"
        assert chunk["context"] in chunk["search_text"]


@pytest.mark.parametrize("numbers", [(0,), (11,), (8, 8)])
def test_invalid_page_metadata_is_rejected(numbers: tuple[int, ...]) -> None:
    with pytest.raises(ValueError, match="страниц"):
        list(
            chunk_pages(
                [page(number, "текст") for number in numbers],
                doc_id="test_manual",
                engines=["Д-1"],
                designation="Д-1 РК",
                page_count=10,
            )
        )


def test_variant_markers_for_yamz_and_zmz() -> None:
    yamz = list(
        chunk_pages(
            [page(1, "Указание для ЯМЗ–238М2 и двигателя V-8.", "yamz236_re")],
            doc_id="yamz236_re",
            engines=["ЯМЗ-236М2"],
            designation="236-3902150-Б РЭ",
            page_count=1,
        )
    )
    assert yamz[0]["variant_flags"] == ["mentions_238", "mentions_v8"]

    zmz = list(
        chunk_pages(
            [page(1, "Этот способ применяется только для ЗМЗ-40905.10.", "zmz409_rk")],
            doc_id="zmz409_rk",
            engines=["ЗМЗ-40904.10", "ЗМЗ-40905.10"],
            designation="Руководство ЗМЗ-409",
            page_count=1,
        )
    )
    assert zmz[0]["variant_flags"] == ["only_40905"]


@pytest.fixture(scope="module")
def corpus(
    manual_page_records: Path,
) -> tuple[dict[str, list[PageRecord]], dict[str, list[ChunkRecord]]]:
    with (ROOT / "config" / "manuals.yaml").open(encoding="utf-8") as file:
        manuals = yaml.safe_load(file)["manuals"]
    pages: dict[str, list[PageRecord]] = defaultdict(list)
    with manual_page_records.open(encoding="utf-8") as file:
        for line in file:
            item: PageRecord = json.loads(line)
            pages[item["doc_id"]].append(item)

    chunks: dict[str, list[ChunkRecord]] = {}
    for manual in manuals:
        doc_id = manual["doc_id"]
        chunks[doc_id] = list(
            chunk_pages(
                pages[doc_id],
                doc_id=doc_id,
                engines=manual["engines"],
                designation=manual["designation"],
                page_count=manual["pages"],
            )
        )
        assert chunks[doc_id]
        ids = set()
        for chunk in chunks[doc_id]:
            first, last = chunk["pdf_pages"]
            assert 1 <= first == last <= manual["pages"]
            assert chunk["doc_id"] == doc_id
            assert chunk["engines"] == manual["engines"]
            assert 0 < len(chunk["text"].strip()) <= 4800
            assert len(chunk["search_text"]) <= 4800
            assert chunk["context"].splitlines()[0] == chunk["section_title"]
            assert chunk["context"] in chunk["search_text"]
            assert chunk["chunk_id"] not in ids
            ids.add(chunk["chunk_id"])
            source = pages[doc_id][first - 1]
            assert chunk["module_code"] == source["module_code"]
            assert " ".join(chunk["text"].split()) in " ".join(
                source["text_clean"].split()
            )
    return pages, chunks


@pytest.mark.parametrize(
    ("doc_id", "first", "last", "value"),
    [
        ("yamz236_rk", 286, 287, "430-470 (43-47)"),
        ("zmz5234_rk", 137, 140, "98…107,8 (10…11)"),
        ("zmz409_rk", 230, 234, "98…107,9 (10…11)"),
    ],
)
def test_torque_footnotes_and_rows_stay_on_their_page_with_units_in_context(
    corpus: tuple[dict[str, list[PageRecord]], dict[str, list[ChunkRecord]]],
    doc_id: str,
    first: int,
    last: int,
    value: str,
) -> None:
    pages, chunks = corpus
    tables = [
        chunk for chunk in chunks[doc_id] if first <= chunk["pdf_pages"][0] <= last
    ]
    assert len(tables) == last - first + 1
    assert value in tables[0]["text"]
    assert {table["context"] for table in tables} == {tables[0]["context"]}
    for number, table in enumerate(tables, start=first):
        assert table["pdf_pages"] == [number, number]
        assert table["text"] == pages[doc_id][number - 1]["text_clean"]
        assert "Н·м (кгс·м)" in table["context"]


def test_long_troubleshooting_table_has_context_on_each_page(
    corpus: tuple[dict[str, list[PageRecord]], dict[str, list[ChunkRecord]]],
) -> None:
    pages, chunks = corpus
    tables = [
        chunk for chunk in chunks["yamz536_re"] if 188 <= chunk["pdf_pages"][0] <= 236
    ]
    assert [table["pdf_pages"][0] for table in tables] == list(range(188, 237))
    for table, page in zip(tables, pages["yamz536_re"][187:236], strict=True):
        assert table["context"] == tables[0]["context"]
        assert "Причины неисправности Способ устранения" in table["context"]
        assert table["text"] == page["text_clean"]


def test_pdf_locations_and_variant_scope_in_real_corpus(
    corpus: tuple[dict[str, list[PageRecord]], dict[str, list[ChunkRecord]]],
) -> None:
    pages, chunks = corpus
    yamz = chunks["yamz236_re"]
    [oil] = [chunk for chunk in yamz if "400-700 кПа" in chunk["text"]]
    assert oil["pdf_pages"] == [19, 19]
    assert oil["section_title"] == "Контроль за работой"
    assert oil["variant_flags"] == []
    [variant] = [
        chunk
        for chunk in yamz
        if chunk["pdf_pages"] == [19, 19] and "ЯМЗ-238ВМ" in chunk["text"]
    ]
    assert variant["variant_flags"] == ["mentions_238"]
    assert "Допускается свечение сигнализатора" in variant["text"]

    towing = (
        "Буксировка автомобиля на расстояние свыше 20 км без отсоединения "
        "карданного вала или выжима сцепления с включенной прямой передачей "
        "не допускается."
    )
    for number in (65, 134):
        assert towing in " ".join(pages["yamz236_re"][number - 1]["text_clean"].split())
        assert any(
            chunk["pdf_pages"] == [number, number]
            and towing in " ".join(chunk["text"].split())
            for chunk in yamz
        )
    assert any(
        chunk["variant_flags"] == ["only_40904"]
        and chunk["pdf_pages"] == [82, 82]
        and "ДМРВ" in chunk["text"]
        for chunk in chunks["zmz409_rk"]
    )
    assert any(
        "partial_40905" in chunk["variant_flags"]
        and "only_40904" not in chunk["variant_flags"]
        and chunk["pdf_pages"] == [90, 90]
        for chunk in chunks["zmz409_rk"]
    )
    assert any(
        chunk["module_code"] == "536-20-050020-050"
        and chunk["pdf_pages"] == [320, 320]
        and "135±15 Н м" in chunk["text"]
        for chunk in chunks["yamz536_rk"]
    )
