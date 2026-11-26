"""Очистка извлечённых строк и выделение метаданных страницы."""

import re
from collections import Counter
from dataclasses import dataclass
from math import ceil
from typing import TypedDict

MARGIN = 0.125
MIN_TEXT_CHARACTERS = 40
_PAGE_NUMBER = re.compile(r"[1-9][0-9]{0,2}")
_MODULE_PAGE = re.compile(r"Страница ([1-9][0-9]*)")
_MODULE_CODE = re.compile(r"536-(?:[0-9]{2}-)+[0-9]{6}-[0-9]{3}")
_WORD_END = re.compile(r"(?<!\w)[A-ZА-ЯЁ]?[a-zа-яё]{2,}[-\u00ad]$")
_WORD_START = re.compile(r"[a-zа-яё]+")
_HYPHENATED_WORD = re.compile(r"\b[a-zа-яё]+-[a-zа-яё]+\b")


@dataclass(frozen=True, slots=True)
class TextLine:
    text: str
    bbox: tuple[float, float, float, float]
    direction: tuple[float, float] = (1.0, 0.0)


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    width: float
    height: float
    text_raw: str
    lines: tuple[TextLine, ...]


class PageRecord(TypedDict):
    doc_id: str
    pdf_page: int
    printed_page: str | None
    module_code: str | None
    text_raw: str
    text_clean: str
    has_text: bool


def normalize_spaces(text: str) -> str:
    return " ".join(text.split())


def _margin(line: TextLine, height: float) -> str | None:
    if line.direction != (1.0, 0.0):
        return None
    if line.bbox[3] <= height * MARGIN:
        return "top"
    if line.bbox[1] >= height * (1 - MARGIN):
        return "bottom"
    return None


def _overlaps(first: TextLine, second: TextLine) -> bool:
    x0, y0, x1, y1 = first.bbox
    other_x0, other_y0, other_x1, other_y1 = second.bbox
    return x0 < other_x1 and other_x0 < x1 and y0 < other_y1 and other_y0 < y1


def _printed_footer(
    doc_id: str, pdf_page: int, page: ExtractedPage, footer: dict[int, TextLine]
) -> tuple[str | None, set[int]]:
    numbers = {
        index: line
        for index, line in footer.items()
        if _PAGE_NUMBER.fullmatch(line.text)
    }
    expected = str(pdf_page - (doc_id == "yamz536_re"))
    for index, line in numbers.items():
        # В конце РК ЗМЗ-5234 печатный номер повторяется. Положение остаётся прежним.
        x0, y0, x1, _ = line.bbox
        zmz_number = (
            doc_id == "zmz5234_rk"
            and 0.49 < (x0 + x1) / (2 * page.width) < 0.57
            and y0 >= 0.90 * page.height
        )
        if line.text == expected or zmz_number:
            # В РК ЯМЗ-236 под отдельными номерами остались перекрытые цифры.
            indices = {
                other for other, item in numbers.items() if _overlaps(line, item)
            }
            return line.text, indices | {index}
    return None, set()


def _module_footer(
    page: ExtractedPage, footer: dict[int, TextLine]
) -> tuple[str | None, str | None, set[int]]:
    printed_page = None
    removed: set[int] = set()
    code_lines: list[tuple[int, TextLine]] = []
    for index, line in footer.items():
        if match := _MODULE_PAGE.fullmatch(line.text):
            printed_page = match[1]
            removed.add(index)
        x0, y0, _, _ = line.bbox
        if x0 >= 0.70 * page.width and y0 < 0.92 * page.height:
            code_lines.append((index, line))

    # Префикс 536 в части PDF-страниц извлекается отдельной строкой.
    code_lines.sort(key=lambda item: item[1].bbox[0])
    code = "".join(line.text.replace(" ", "") for _, line in code_lines)
    if _MODULE_CODE.fullmatch(code):
        return printed_page, code, removed | {index for index, _ in code_lines}
    return printed_page, None, removed


def _adjacent_lines(first: TextLine, second: TextLine) -> bool:
    if first.direction != second.direction:
        return False

    # Проверяем шаг строки и отступ вдоль её направления, в том числе в повёрнутых таблицах.
    dx, dy = first.direction
    x0, y0, x1, y1 = first.bbox
    next_x, next_y, next_x1, next_y1 = second.bbox
    height = abs(dy) * (x1 - x0) + abs(dx) * (y1 - y0)
    advance = dx * (next_y - y0) - dy * (next_x - x0)
    indent_x = next_x - x0 if dx >= 0 else next_x1 - x1
    indent_y = next_y - y0 if dy >= 0 else next_y1 - y1
    indent = dx * indent_x + dy * indent_y
    return 0.4 * height <= advance <= 2.3 * height and abs(indent) <= 3.5 * height


def _join_wraps(lines: list[TextLine], hyphenated: set[str]) -> str:
    output: list[str] = []
    for index, line in enumerate(lines):
        word_end = _WORD_END.search(lines[index - 1].text) if index else None
        word_start = _WORD_START.match(line.text)
        if not (word_end and word_start and _adjacent_lines(lines[index - 1], line)):
            output.append(line.text)
            continue
        previous = output[-1]
        wrapped = word_end[0] + word_start[0]
        # Сохраняем дефис, если это написание есть в руководстве на одной строке.
        prefix = previous if wrapped.lower() in hyphenated else previous[:-1]
        output[-1] = prefix + line.text
    return "\n".join(output)


def clean_pages(doc_id: str, pages: list[ExtractedPage]) -> list[PageRecord]:
    margins = [
        {
            index: edge
            for index, line in enumerate(page.lines)
            if (edge := _margin(line, page.height))
        }
        for page in pages
    ]
    counts: Counter[tuple[str, str]] = Counter()
    for page, edges in zip(pages, margins, strict=True):
        counts.update(
            {
                (edge, page.lines[index].text)
                for index, edge in edges.items()
                if not page.lines[index].text.isdecimal()
            }
        )
    # Считаем страницы, чтобы частые строки из одной таблицы не стали колонтитулом.
    threshold = max(3, ceil(len(pages) * 0.20))
    recurring = {key for key, count in counts.items() if count >= threshold}
    hyphenated = {
        word
        for page in pages
        for word in _HYPHENATED_WORD.findall(page.text_raw.lower())
    }

    records: list[PageRecord] = []
    for pdf_page, (page, edges) in enumerate(zip(pages, margins, strict=True), start=1):
        footer = {
            index: page.lines[index]
            for index, edge in edges.items()
            if edge == "bottom"
        }
        module_code = None
        if doc_id == "yamz536_rk":
            printed_page, module_code, removed = _module_footer(page, footer)
        else:
            printed_page, removed = _printed_footer(doc_id, pdf_page, page, footer)
        text_clean = _join_wraps(
            [
                line
                for index, line in enumerate(page.lines)
                if index not in removed
                and (edges.get(index), line.text) not in recurring
            ],
            hyphenated,
        )
        records.append(
            {
                "doc_id": doc_id,
                "pdf_page": pdf_page,
                "printed_page": printed_page,
                "module_code": module_code,
                "text_raw": page.text_raw,
                "text_clean": text_clean,
                "has_text": sum(char.isalnum() for char in text_clean)
                >= MIN_TEXT_CHARACTERS,
            }
        )
    return records
