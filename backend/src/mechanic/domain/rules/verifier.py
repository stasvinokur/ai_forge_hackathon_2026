"""Сверка величин с процитированными фрагментами руководств."""

from collections.abc import Iterable
from typing import NamedTuple

from mechanic.domain.models import Evidence, Reference
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.numbers import (
    NumberMatch,
    Quantity,
    extract_quantities,
    extract_table_quantities,
)


class VerificationResult(NamedTuple):
    unsupported_numbers: tuple[NumberMatch, ...]
    unknown_chunk_ids: tuple[str, ...]
    cited_evidence: tuple[Evidence, ...]

    @property
    def ok(self) -> bool:
        return not (self.unsupported_numbers or self.unknown_chunk_ids)

    @property
    def references(self) -> tuple[Reference, ...]:
        return tuple(
            dict.fromkeys(
                ref for chunk in self.cited_evidence for ref in chunk.references
            )
        )


def source_quantities(text: str, context: str = "") -> set[Quantity]:
    text = sanitize_external_text(text).text
    context = sanitize_external_text(context).text
    return {
        *(match.quantity for match in extract_quantities(text)),
        *extract_table_quantities(text, context or text),
    }


def verify_answer(
    answer: str,
    *,
    cited_chunk_ids: Iterable[str],
    evidence: Iterable[Evidence],
) -> VerificationResult:
    """Принимает найденные для двигателя машины источники и ссылки ответа на их чанки."""
    by_id = {chunk.chunk_id: chunk for chunk in evidence}
    cited = []
    unknown = []
    for chunk_id in dict.fromkeys(cited_chunk_ids):
        if chunk_id in by_id:
            cited.append(by_id[chunk_id])
        else:
            unknown.append(chunk_id)

    supported: set[Quantity] = set()
    for chunk in cited:
        context = sanitize_external_text(chunk.context or "").text
        supported.update(match.quantity for match in extract_quantities(context))
        supported.update(source_quantities(chunk.text, chunk.context or ""))
    unsupported = tuple(
        match for match in extract_quantities(answer) if match.quantity not in supported
    )
    return VerificationResult(unsupported, tuple(unknown), tuple(cited))
