"""Рендер страниц PDF с номерами от 1."""

import re
from pathlib import Path
from threading import Lock

import pymupdf

from mechanic.application.errors import ContractError, NotFound

_DOC_ID = re.compile(r"[a-zA-Z0-9_-]+")
_PDF_NOT_FOUND = "PDF не загружен. Выполните make manuals."
# PyMuPDF не поддерживает параллельную работу из нескольких потоков.
_PDF_LOCK = Lock()


class PdfPageRenderer:
    def __init__(self, manuals_dir: Path) -> None:
        self._manuals_dir = manuals_dir.resolve()

    def render(self, doc_id: str, pdf_page: int, highlight: str | None = None) -> bytes:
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
                if highlight and (fragment := " ".join(highlight.split())):
                    matches = page.search_for(fragment, quads=True)
                    if matches:
                        page.add_highlight_annot(matches)
                return page.get_pixmap(dpi=144).tobytes("png")
        except pymupdf.FileNotFoundError:
            raise NotFound(_PDF_NOT_FOUND) from None
        except pymupdf.FileDataError:
            raise ContractError("Не удалось открыть PDF руководства.") from None
