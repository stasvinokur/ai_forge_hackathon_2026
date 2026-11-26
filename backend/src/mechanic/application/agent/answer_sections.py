"""Проверка и публикация целых шагов с выдержками из источников."""

import re
from collections.abc import Iterable, Sequence
from typing import NamedTuple

from pydantic import JsonValue

from mechanic.domain.models import Evidence
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.verifier import source_quantities, verify_answer

from .events import evidence_citations
from .tools import FinalAnswerArgs

_STEP_MARKER = r"[ \t]*(?:\d+[.)]|[-•])\s+"
_STEP_SPLIT = re.compile(rf"\n\s*\n|\n(?={_STEP_MARKER})")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])")
_INCOMPLETE = re.compile(
    r"\[не найдено в руководстве\]|"
    r"\d\s*[+−±]\s*(?=(?:мм|см|кПа)\b|[,;.)]|$)|"
    r"Ø\s*\d+(?:[.,]\d+)?\s*[+−±]\s*\d+(?:[.,]\d+)?(?![\d.,])"
    r"(?!\s*(?:мм|см)\b)",
    re.IGNORECASE,
)
_WORD = re.compile(r"[а-яёa-z]{4,}", re.IGNORECASE)
_EXCERPT_LIMIT = 160


class _Part(NamedTuple):
    text: str
    sources: tuple[Evidence, ...]
    unsupported: tuple[str, ...]


class CheckedSections(NamedTuple):
    sections: dict[str, JsonValue]
    evidence: tuple[Evidence, ...]
    unsupported: tuple[str, ...]
    unknown: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not (self.unsupported or self.unknown)


def _part(text: str, ids: Sequence[str], evidence: Iterable[Evidence]) -> _Part:
    checked = verify_answer(text, cited_chunk_ids=ids, evidence=evidence)
    numbers = tuple(match.text for match in checked.unsupported_numbers)
    incomplete = tuple(match[0] for match in _INCOMPLETE.finditer(text))
    return _Part(text, checked.cited_evidence, numbers + incomplete)


def _excerpt(chunk: Evidence, claim: str) -> str:
    text = sanitize_external_text(chunk.text).text
    terms = {word[:5] for word in _WORD.findall(claim.casefold())}
    quantities = source_quantities(claim)
    # Небольшая выдержка с максимальным совпадением слов и величин.
    # Пропускаем строки, изменённые щитом, чтобы сохранить дословность.
    candidates = []
    for line in text.splitlines():
        if not line.strip():
            continue
        starts = (0,)
        if len(line) > _EXCERPT_LIMIT:
            starts += tuple(
                word.start() for word in _WORD.finditer(line) if word.start()
            )
        for start in starts:
            quote = line[start : start + _EXCERPT_LIMIT].strip()
            if quote and quote in chunk.text:
                overlap = len(
                    terms & {word[:5] for word in _WORD.findall(quote.casefold())}
                )
                values = (
                    len(quantities & source_quantities(quote, chunk.context or ""))
                    if quantities
                    else 0
                )
                candidates.append((values, overlap, len(quote), quote))
    return max(candidates, default=(0, 0, 0, ""))[3]


def _step_sources(part: _Part) -> tuple[Evidence, ...]:
    if len(part.sources) <= 1:
        return part.sources
    quantities = source_quantities(part.text)
    matched = tuple(
        chunk
        for chunk in part.sources
        if quantities & source_quantities(chunk.text, chunk.context or chunk.text)
    )
    if matched:
        return matched
    terms = {word[:5] for word in _WORD.findall(part.text.casefold())}
    scores = [
        (
            len(terms & {word[:5] for word in _WORD.findall(chunk.text.casefold())}),
            chunk,
        )
        for chunk in part.sources
    ]
    score, best = max(scores, key=lambda item: item[0])
    return (best,) if score else ()


def _info_note(sources: Iterable[Evidence]) -> str:
    refs = dict.fromkeys(
        f"{item.designation}, стр. {page}"
        for item in sources
        for page in item.pdf_pages
    )
    return (
        "Шаг с непроверенной величиной пропущен. Точное значение — по руководству, "
        + "; ".join(refs)
        + "."
        if refs
        else "Шаг с непроверенной величиной пропущен. Сверьте точное значение по руководству."
    )


def check_sections(
    answer: FinalAnswerArgs, evidence: Iterable[Evidence]
) -> CheckedSections:
    evidence = tuple(evidence)
    fields = answer.sections
    ids = answer.evidence_ids
    sources = verify_answer("", cited_chunk_ids=ids, evidence=evidence)
    sections: dict[str, JsonValue] = {}
    rejected: list[Evidence] = []
    unsupported = []
    removed = False
    for name in type(fields).model_fields:
        value = getattr(fields, name)
        if value is None:
            continue
        is_steps = name in ("checks", "repair")
        if is_steps:
            parts = [
                _part(re.sub(rf"^{_STEP_MARKER}", "", step), ids, evidence)
                for step in _STEP_SPLIT.split(value)
                if step.strip()
            ]
        else:
            part = _part(value, ids, evidence)
            parts = (
                [part]
                if not part.unsupported
                else [
                    _part(text, ids, evidence)
                    for block in _STEP_SPLIT.split(value)
                    for text in (
                        [block]
                        if re.match(_STEP_MARKER, block)
                        else _SENTENCE.split(block)
                    )
                ]
            )
        verified: list[str] = []
        verified_steps: list[JsonValue] = []
        for part in parts:
            if part.unsupported:
                removed = True
                unsupported.extend(part.unsupported)
                rejected.extend(_step_sources(part))
                continue
            if not is_steps:
                verified.append(part.text)
                continue
            citations: list[JsonValue] = []
            for chunk in _step_sources(part):
                if len(chunk.pdf_pages) == 1 and (
                    excerpt := _excerpt(chunk, part.text)
                ):
                    for citation in evidence_citations((chunk,)):
                        assert isinstance(citation, dict)
                        citations.append({**citation, "excerpt": excerpt})
            if citations:
                verified_steps.append({"text": part.text, "citations": citations})
        if verified_steps:
            sections[name] = {"steps": verified_steps}
        if verified:
            sections[name] = "\n\n".join(verified)
    if removed:
        name = "answer" if answer.kind == "direct" else "limitations"
        sections[name] = "\n\n".join(
            part for part in (str(sections.get(name, "")), _info_note(rejected)) if part
        )
    return CheckedSections(
        sections,
        sources.cited_evidence,
        tuple(dict.fromkeys(unsupported)),
        sources.unknown_chunk_ids,
    )
