from pathlib import Path

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from mechanic.application.ports import HighlightStatus, PageRendererPort
from mechanic.domain.models import Role, User
from mechanic.infrastructure.pdf_renderer import PdfPageRenderer
from mechanic.presentation.api.auth import require_consent
from mechanic.presentation.api.workshop import router

_EXACT = "Давление масла — 120 кПа."
_WRAPPED = "Проверка разъема – про\u00adверяется после остывания."
_START = "После остановки двигателя снимите защитную"
_END = "состояние контактов и установите крышку."
_MISSING = "Текст отсутствует в этом руководстве."


@pytest.fixture(scope="module")
def renderer(tmp_path_factory: pytest.TempPathFactory) -> PageRendererPort:
    directory: Path = tmp_path_factory.mktemp("pdf")
    with pymupdf.open() as document:
        page = document.new_page(width=420, height=180)
        font = pymupdf.Font("cjk")
        page.insert_font(fontname="fixture", fontbuffer=font.buffer)
        page.insert_text(
            (24, 24),
            "Проверка разъёма — прове-\nряется после остывания.\n"
            f"{_EXACT}\n{_START} крышку.\n"
            f"Между строками другой текст руководства.\nПроверьте {_END}",
            fontname="fixture",
        )
        split_page = document.new_page(width=420, height=160)
        split_page.insert_font(fontname="fixture", fontbuffer=font.buffer)
        split_page.insert_text((24, 30), "Отсоедините разъё-", fontname="fixture")
        split_page.insert_text((24, 52), "мы — снимите крышку.", fontname="fixture")
        document.save(directory / "manual.pdf")
    return PdfPageRenderer(directory)


@pytest.mark.parametrize(
    ("fragment", "expected"),
    [
        (None, HighlightStatus.NONE),
        (" \u00a0 ", HighlightStatus.NOT_FOUND),
        (_EXACT, HighlightStatus.FOUND),
        ("Давление\u00a0 масла   − １２０ кПа.", HighlightStatus.FOUND),
        (_WRAPPED, HighlightStatus.FOUND),
        ("Проверка разъ-\nема ‑ проверяется после остывания.", HighlightStatus.FOUND),
        (f"{_START}… {_END}", HighlightStatus.PARTIAL),
        (
            f"{_START} … отсутствующий конец длинной выдержки из руководства",
            HighlightStatus.PARTIAL,
        ),
        (f"В начале другой текст выдержки … {_END}", HighlightStatus.PARTIAL),
        (_MISSING, HighlightStatus.NOT_FOUND),
    ],
)
def test_render_highlight(
    renderer: PageRendererPort, fragment: str | None, expected: HighlightStatus
) -> None:
    plain = renderer.render_with_highlight("manual", 1)
    page = renderer.render_with_highlight("manual", 1, fragment)
    assert page.highlight is expected
    assert (page.png != plain.png) == (
        expected in (HighlightStatus.FOUND, HighlightStatus.PARTIAL)
    )


def test_highlights_word_wrapped_across_pdf_blocks(renderer: PageRendererPort) -> None:
    plain = renderer.render_with_highlight("manual", 2)
    page = renderer.render_with_highlight(
        "manual", 2, "Отсоедините разъемы – снимите крышку."
    )
    assert page.highlight is HighlightStatus.FOUND
    assert page.png != plain.png


def test_partial_highlights_both_anchors(renderer: PageRendererPort) -> None:
    both = renderer.render_with_highlight("manual", 1, f"{_START}… {_END}")
    start_only = renderer.render_with_highlight("manual", 1, f"{_START} …")
    end_only = renderer.render_with_highlight("manual", 1, f"… {_END}")
    assert both.highlight is HighlightStatus.PARTIAL
    assert start_only.highlight is HighlightStatus.PARTIAL
    assert end_only.highlight is HighlightStatus.PARTIAL
    assert both.png != start_only.png and both.png != end_only.png


def test_page_png_exposes_highlight_status(renderer: PageRendererPort) -> None:
    app = FastAPI()
    app.include_router(router)
    app.state.page_renderer = renderer
    app.dependency_overrides[require_consent] = lambda: User(
        login="mechanic-test", role=Role.MECHANIC
    )
    with TestClient(app) as client:
        for fragment, status in [
            (None, "none"),
            (_WRAPPED, "found"),
            (f"{_START} … {_END}", "partial"),
            (_MISSING, "not_found"),
        ]:
            response = client.get(
                "/api/pages/manual/1.png",
                params={"highlight": fragment} if fragment is not None else {},
            )
            assert response.status_code == 200
            assert response.headers["content-type"] == "image/png"
            assert response.headers["X-Highlight"] == status
            assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
