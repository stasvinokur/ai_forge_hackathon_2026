"""Адаптер текстового слоя PDF на базе PyMuPDF."""

from pathlib import Path

import pymupdf

from .page_cleanup import (
    ExtractedPage,
    PageRecord,
    TextLine,
    clean_pages,
    normalize_spaces,
)


def extract_pdf_pages(path: Path, doc_id: str, expected_pages: int) -> list[PageRecord]:
    pages: list[ExtractedPage] = []
    try:
        with pymupdf.open(path) as pdf:
            if pdf.page_count != expected_pages:
                raise ValueError(
                    f"ожидалось {expected_pages} стр., найдено {pdf.page_count}"
                )
            for page in pdf:
                text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
                layout = text_page.extractDICT()
                lines: list[TextLine] = []
                for block in layout["blocks"]:
                    for line in block["lines"]:
                        text = normalize_spaces(
                            "".join(span["text"] for span in line["spans"])
                        )
                        if text:
                            lines.append(TextLine(text, line["bbox"], line["dir"]))
                pages.append(
                    ExtractedPage(
                        width=layout["width"],
                        height=layout["height"],
                        text_raw=text_page.extractText(),
                        lines=tuple(lines),
                    )
                )
    except pymupdf.FileDataError:
        raise ValueError("не удалось открыть PDF") from None
    return clean_pages(doc_id, pages)
