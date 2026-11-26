"""Варианты деталей черновика и привязка артикулов к руководству."""

import re
from collections.abc import Iterable, Sequence

from pydantic import BaseModel

from mechanic.domain.models import Evidence, NonEmptyText, Reference, TicketRequest
from mechanic.domain.parts import PART_NUMBER, PartDetails
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.ticket_policy import TicketPolicyError, supported_spare_parts

_TABLE_LABEL = re.compile(
    r"^(?:наименование\b.*|обозначение\b.*|(?:сборочной|единицы)\s*$)",
    re.IGNORECASE,
)
_POSITION = re.compile(r"^\d+[.)]?\s*[-–—.]\s*")
_TABLE_REFERENCE = re.compile(r"(?:[-–—]|см\.\s+графу\b.*)", re.IGNORECASE)


class DraftPart(PartDetails, frozen=True):
    manual: NonEmptyText
    from_kit: bool
    condition: NonEmptyText | None = None
    preselect: bool = True

    @property
    def reference(self) -> Reference:
        return Reference(manual=self.manual, pdf_page=self.pdf_page)


class DraftParts(BaseModel, frozen=True):
    base_references: tuple[Reference, ...]
    items: tuple[DraftPart, ...]

    @classmethod
    def from_request(
        cls, request: TicketRequest, evidence: Sequence[Evidence]
    ) -> DraftParts:
        items = []
        references = set(request.references)
        cited = [chunk for chunk in evidence if references.intersection(chunk.references)]
        for designation in dict.fromkeys(request.spare_parts):
            named = find_part(designation, cited)
            if named is not None:
                chunk, name = named
            else:
                chunk = next(
                    (
                        item
                        for item in cited
                        if supported_spare_parts((designation,), (item,))
                    ),
                    None,
                )
                name = None
            if chunk is None:
                continue
            page = next(ref.pdf_page for ref in chunk.references if ref in references)
            items.append(
                DraftPart(
                    designation=designation,
                    name=name,
                    qty=1,
                    manual=chunk.designation,
                    doc_id=chunk.doc_id,
                    pdf_page=page,
                    from_kit=False,
                )
            )
        return cls(base_references=request.references, items=tuple(items))

    def select(self, request: TicketRequest, designations: Sequence[str]) -> TicketRequest:
        selected = set(designations)
        if selected.difference(item.designation for item in self.items):
            raise TicketPolicyError("Выберите детали из списка этого черновика.")
        items = tuple(item for item in self.items if item.designation in selected)
        references = dict.fromkeys(
            (*self.base_references, *(item.reference for item in items if item.from_kit))
        )
        return request.model_copy(
            update={
                "spare_parts": tuple(item.designation for item in items),
                "references": tuple(references),
            }
        )


def find_part(
    designation: str, evidence: Iterable[Evidence]
) -> tuple[Evidence, str] | None:
    for chunk in evidence:
        if not supported_spare_parts((designation,), (chunk,)):
            continue
        text = sanitize_external_text(chunk.text).text
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        for index, line in enumerate(lines):
            for part in PART_NUMBER.finditer(line):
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
    return bool(PART_NUMBER.fullmatch(line) or _TABLE_REFERENCE.fullmatch(line))


def _clean_name(text: str) -> str:
    name = _POSITION.sub("", text.strip()).strip(" \t-–—:;,()")
    if not re.search(r"[А-Яа-яЁёA-Za-z]", name) or PART_NUMBER.search(name):
        return ""
    return name if len(name.split()) <= 12 else ""
