"""Статус итогового ответа по результатам поиска и проверки."""

from enum import StrEnum


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    PARTIAL = "partial"
    CONFLICT = "conflict"
    NOT_FOUND = "not_found"
    REFUSED = "refused"


def resolve_answer_status(
    *,
    refusal_reason: str | None,
    search_failed: bool,
    has_norms_conflict: bool,
    diagnostic: bool,
    has_manual_citations: bool,
    has_steps: bool,
    has_uncited_steps: bool,
    removed_numbers: bool,
) -> AnswerStatus:
    if refusal_reason in {"unsupported_engine", "different_engine", "inapplicable"}:
        return AnswerStatus.REFUSED
    if refusal_reason is not None or search_failed:
        return AnswerStatus.NOT_FOUND
    if has_norms_conflict:
        return AnswerStatus.CONFLICT
    if removed_numbers or has_uncited_steps:
        return AnswerStatus.PARTIAL
    if has_manual_citations or (diagnostic and not has_steps):
        return AnswerStatus.ANSWERED
    return AnswerStatus.PARTIAL
