"""Рендер страниц PDF с номерами от 1."""

import re
from pathlib import Path
from threading import Lock
from typing import cast
from unicodedata import category, normalize

import pymupdf

from mechanic.application.errors import ContractError, NotFound
from mechanic.application.ports import HighlightStatus, RenderedPage

_DOC_ID = re.compile(r"[a-zA-Z0-9_-]+")
_PDF_NOT_FOUND = "PDF не загружен. Выполните make manuals."
_SOFT_HYPHEN = "\u00ad"
_WRAPPED_WORD = re.compile(
    r"(?<=[^\W\d_])[-\u00ad][^\S\r\n]*(?:\r\n?|\n)[^\S\r\n]*(?=[^\W\d_])"
)
_OMISSION = re.compile(r"\[\s*\.{3,}\s*\]|\.{3,}")
_ANCHOR_WORDS = 5
# PyMuPDF не поддерживает параллельную работу из нескольких потоков.
_PDF_LOCK = Lock()


def _normalize_typography(text: str) -> str:
    text = normalize("NFKC", text).casefold().replace("ё", "е")
    return "".join(
        "-" if char == "−" or category(char) == "Pd" else char for char in text
    )


def _page_words(page: pymupdf.Page) -> tuple[list[str], list[list[pymupdf.Rect]]]:
    words: list[str] = []
    rectangles: list[list[pymupdf.Rect]] = []
    previous_line: tuple[int, int] | None = None
    previous_text = ""
    line_left = 0.0
    extracted = cast(
        list[tuple[float, float, float, float, str, int, int, int]],
        page.get_text("words"),
    )
    for x0, y0, x1, y1, raw, block, line, _ in extracted:
        text = _normalize_typography(raw)
        parts = text.replace(_SOFT_HYPHEN, "").split()
        if not parts:
            continue
        rect = pymupdf.Rect(x0, y0, x1, y1)
        if previous_line != (block, line):
            if previous_line is not None and _WRAPPED_WORD.search(
                f"{previous_text}\n{text}"
            ):
                last_rect = rectangles[-1][-1]
                # Соседние строки PDF могут находиться в разных текстовых блоках.
                same_column = (
                    0 < y0 - last_rect.y0 <= 2.3 * last_rect.height
                    and abs(x0 - line_left) <= 3.5 * last_rect.height
                )
                if previous_line == (block, line - 1) or same_column:
                    words[-1] = words[-1].removesuffix("-") + parts.pop(0)
                    rectangles[-1].append(rect)
            line_left = x0
        words.extend(parts)
        rectangles.extend([rect] for _ in parts)
        previous_line = (block, line)
        previous_text = text
    return words, rectangles


def _matching_rects(
    words: list[str], rectangles: list[list[pymupdf.Rect]], *fragments: list[str]
) -> list[pymupdf.Rect]:
    matched: set[int] = set()
    for fragment in fragments:
        size = len(fragment)
        for start in range(len(words) - size + 1):
            if words[start] == fragment[0] and words[start : start + size] == fragment:
                matched.update(range(start, start + size))
    return [rect for index in sorted(matched) for rect in rectangles[index]]


def _highlight_page(page: pymupdf.Page, highlight: str | None) -> HighlightStatus:
    if highlight is None:
        return HighlightStatus.NONE
    fragment = " ".join(highlight.split())
    if not fragment:
        return HighlightStatus.NOT_FOUND
    exact = page.search_for(fragment, quads=True)
    if exact:
        page.add_highlight_annot(exact)
        return HighlightStatus.FOUND

    normalized = _WRAPPED_WORD.sub("", _normalize_typography(highlight))
    normalized = normalized.replace(_SOFT_HYPHEN, "")
    fragment_words = normalized.split()
    if not fragment_words:
        return HighlightStatus.NOT_FOUND
    words, rectangles = _page_words(page)
    full = _matching_rects(words, rectangles, fragment_words)
    if full:
        page.add_highlight_annot(full)
        return HighlightStatus.FOUND

    anchors = _OMISSION.sub(" ", normalized).split()
    if len(anchors) >= _ANCHOR_WORDS:
        partial = _matching_rects(
            words, rectangles, anchors[:_ANCHOR_WORDS], anchors[-_ANCHOR_WORDS:]
        )
        if partial:
            page.add_highlight_annot(partial)
            return HighlightStatus.PARTIAL
    return HighlightStatus.NOT_FOUND


class PdfPageRenderer:
    def __init__(self, manuals_dir: Path) -> None:
        self._manuals_dir = manuals_dir.resolve()

    def render_with_highlight(
        self, doc_id: str, pdf_page: int, highlight: str | None = None
    ) -> RenderedPage:
        if not _DOC_ID.fullmatch(doc_id):
            raise NotFound(_PDF_NOT_FOUND)
        path = (self._manuals_dir / f"{doc_id}.pdf").resolve()
        if not path.is_relative_to(self._manuals_dir):
            raise NotFound(_PDF_NOT_FOUND)
        try:
            with _PDF_LOCK, pymupdf.open(path) as document:
                if not 1 <= pdf_page <= document.page_count:
                    raise NotFound("Страница руководства не найдена.")
                page = document.load_page(pdf_page - 1)
                status = _highlight_page(page, highlight)
                return RenderedPage(
                    png=page.get_pixmap(dpi=144).tobytes("png"), highlight=status
                )
        except pymupdf.FileNotFoundError:
            raise NotFound(_PDF_NOT_FOUND) from None
        except pymupdf.FileDataError:
            raise ContractError("Не удалось открыть PDF руководства.") from None
