from pathlib import Path

import pymupdf
import pytest

from mechanic.infrastructure.rag.page_cleanup import (
    ExtractedPage,
    TextLine,
    clean_pages,
    normalize_spaces,
)
from mechanic.infrastructure.rag.pdf_pages import extract_pdf_pages


@pytest.fixture
def wrapped_page() -> ExtractedPage:
    raw_lines = [
        "  Давление масла  400-700\u00a0кПа, предвари-",
        "тельный момент 135±15\u202fН\u2009м.",
        "Блок ци-",
        "линдров покрыт защитной смазкой.",
        "Диапазон 400-",
        "700 кПа",
        "Соеди-",
        "нить",
        "Согласовано с заводом-",
        "изготовителем.",
        "Рекомендовано заводом-изготовителем.",
    ]
    positions = [
        (50, 200),
        (30, 212),
        (50, 230),
        (30, 242),
        (30, 260),
        (30, 272),
        (30, 290),
        (250, 302),
        (30, 330),
        (30, 342),
        (30, 366),
    ]
    lines = tuple(
        TextLine(normalize_spaces(text), (x, y, x + 150, y + 10))
        for text, (x, y) in zip(raw_lines, positions, strict=True)
    )
    return ExtractedPage(600, 800, "\n".join(raw_lines) + "\n", lines)


def test_cleanup_joins_word_wraps_and_preserves_values(
    wrapped_page: ExtractedPage,
) -> None:
    page = clean_pages("manual", [wrapped_page])[0]

    assert page["text_clean"].splitlines() == [
        "Давление масла 400-700 кПа, предварительный момент 135±15 Н м.",
        "Блок цилиндров покрыт защитной смазкой.",
        "Диапазон 400-",
        "700 кПа",
        "Соеди-",
        "нить",
        "Согласовано с заводом-изготовителем.",
        "Рекомендовано заводом-изготовителем.",
    ]
    assert page["text_raw"] == wrapped_page.text_raw
    assert page["has_text"] is True


def test_recurring_margins_are_counted_by_page() -> None:
    header = TextLine("Руководство по ремонту", (100, 20, 400, 30))
    footer = TextLine("Дата издания", (100, 730, 400, 740))
    body = TextLine(header.text, (100, 200, 400, 210))
    rare = TextLine("Заголовок таблицы", (100, 40, 400, 50))
    pages = [
        ExtractedPage(600, 800, "", (header, rare, rare, rare, body, footer)),
        ExtractedPage(600, 800, "", (header, footer)),
        ExtractedPage(600, 800, "", (header, footer)),
    ]

    first, second, third = clean_pages("manual", pages)

    assert first["text_clean"].splitlines() == [
        rare.text,
        rare.text,
        rare.text,
        body.text,
    ]
    assert second["text_clean"] == third["text_clean"] == ""
    assert second["has_text"] is False


def test_printed_number_is_only_removed_from_footer() -> None:
    diagram = ExtractedPage(600, 800, "Обложка\n", ())
    body_number = TextLine("189", (100, 220, 120, 230))
    footer_number = TextLine("189", (500, 714, 520, 724))
    page = ExtractedPage(600, 800, "189\n189\n", (body_number, footer_number))

    records = clean_pages("yamz536_re", [diagram] * 189 + [page])

    assert records[0]["printed_page"] is None
    assert records[-1]["pdf_page"] == 190
    assert records[-1]["printed_page"] == "189"
    assert records[-1]["text_clean"] == "189"
    assert records[-1]["has_text"] is False


def test_module_footer_reassembles_code_and_preserves_body_references() -> None:
    reference = TextLine("536-20-050020-070", (380, 644, 560, 656))
    suffix = TextLine("-20-050020-050", (480, 717, 558, 729))
    prefix = TextLine("536", (462, 717, 480, 729))
    number = TextLine("Страница 4", (494, 752, 558, 764))
    page = ExtractedPage(595, 800, "", (reference, suffix, number, prefix))

    record = clean_pages("yamz536_rk", [page])[0]

    assert record["module_code"] == "536-20-050020-050"
    assert record["printed_page"] == "4"
    assert record["text_clean"] == reference.text


def test_centered_zmz_footer_can_differ_from_pdf_number() -> None:
    number = TextLine("154", (301, 786, 326, 802))
    page = ExtractedPage(595, 842, "", (number,))

    record = clean_pages("zmz5234_rk", [page])[0]

    assert record["printed_page"] == "154"
    assert record["text_clean"] == ""


def test_pdf_extraction_uses_reading_order_and_removes_the_footer(
    tmp_path: Path,
) -> None:
    path = tmp_path / "manual.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 100), "Tow only")
        page.insert_text((40, 130), "the drive shaft.")
        page.insert_text((40, 115), "after disconnecting")
        page.insert_text((40, 805), "1")
        pdf.save(path)

    [record] = extract_pdf_pages(path, doc_id="manual", expected_pages=1)

    assert (
        " ".join(record["text_raw"].split())
        == "Tow only after disconnecting the drive shaft. 1"
    )
    assert record["text_clean"] == "Tow only\nafter disconnecting\nthe drive shaft."
    assert record["printed_page"] == "1"
