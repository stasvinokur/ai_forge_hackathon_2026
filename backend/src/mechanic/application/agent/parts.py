"""Привязка артикула к наименованию и фрагменту руководства."""

import re
from collections.abc import Iterable

from mechanic.domain.models import Evidence
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.ticket_policy import supported_spare_parts

_PART_NUMBER = re.compile(
    r"(?<!\w)(?<!\w[-‐‑–./])(?=[\w‐‑–./-]*[0-9]{3})"
    r"[^\W_]+(?:[-‐‑–./][^\W_]+)*(?!\w|[-‐‑–./]\w)"
)
_TABLE_LABEL = re.compile(
    r"^(?:наименование\b.*|обозначение\b.*|(?:сборочной|единицы)\s*$)",
    re.IGNORECASE,
)
_POSITION = re.compile(r"^\d+[.)]?\s*[-–—.]\s*")
_TABLE_REFERENCE = re.compile(r"(?:[-–—]|см\.\s+графу\b.*)", re.IGNORECASE)


def find_part(
    designation: str, evidence: Iterable[Evidence]
) -> tuple[Evidence, str] | None:
    if _PART_NUMBER.fullmatch(designation) is None or (
        designation.isdecimal() and len(designation) < 4
    ):
        return None
    for chunk in evidence:
        if not supported_spare_parts((designation,), (chunk,)):
            continue
        text = sanitize_external_text(chunk.text).text
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            for part in _PART_NUMBER.finditer(line):
                if part[0] == designation and (name := _name(lines, index, part)):
                    return chunk, name
    return None


def _name(lines: list[str], index: int, part: re.Match[str]) -> str:
    line = lines[index]
    if part[0] != line:
        before = line[: part.start()].rsplit(";", 1)[-1]
        after = line[part.end() :].split(";", 1)[0]
        return _clean_name(before) or _clean_name(after)

    # В таблицах РК наименования и обозначения часто извлечены по колонкам.
    start = index
    while start > 0 and _designation_cell(lines[start - 1]):
        start -= 1
    end = index + 1
    while end < len(lines) and _designation_cell(lines[end]):
        end += 1
    names = []
    for row in reversed(lines[:start]):
        if _TABLE_LABEL.match(row) or not (name := _clean_name(row)):
            break
        names.append(name)
    names.reverse()
    if len(names) == end - start:
        return names[index - start]
    if names and all(row[0].islower() for row in names[1:]):
        return _clean_name(" ".join(names))
    return ""


def _designation_cell(line: str) -> bool:
    return bool(_PART_NUMBER.fullmatch(line) or _TABLE_REFERENCE.fullmatch(line))


def _clean_name(text: str) -> str:
    name = _POSITION.sub("", text.strip()).strip(" \t-–—:;,()")
    if not re.search(r"[А-Яа-яЁёA-Za-z]", name) or _PART_NUMBER.search(name):
        return ""
    return name if len(name.split()) <= 12 else ""
