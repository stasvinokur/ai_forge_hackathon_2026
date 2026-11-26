"""Сверка величин с процитированными фрагментами руководств."""

from collections.abc import Iterable
from typing import NamedTuple

from mechanic.domain.models import Evidence, Reference
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.numbers import NumberMatch, extract_quantities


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

    supported = {
        match.quantity
        for chunk in cited
        for match in extract_quantities(sanitize_external_text(chunk.text).text)
    }
    unsupported = tuple(
        match for match in extract_quantities(answer) if match.quantity not in supported
    )
    return VerificationResult(unsupported, tuple(unknown), tuple(cited))
