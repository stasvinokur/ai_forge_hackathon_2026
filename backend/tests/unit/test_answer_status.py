from functools import partial

import pytest

from mechanic.domain.rules.answer_status import AnswerStatus, resolve_answer_status

_status = partial(
    resolve_answer_status,
    refusal_reason=None,
    search_failed=False,
    has_norms_conflict=False,
    diagnostic=False,
    has_manual_citations=True,
    has_steps=False,
    has_uncited_steps=False,
    removed_numbers=False,
)


@pytest.mark.parametrize(
    "reason", ["unsupported_engine", "different_engine", "inapplicable"]
)
def test_rule_refusal_takes_precedence(reason: str) -> None:
    assert (
        _status(refusal_reason=reason, search_failed=True, has_norms_conflict=True)
        == AnswerStatus.REFUSED
    )


@pytest.mark.parametrize("reason", ["low_relevance", "insufficient_data"])
def test_search_refusal_takes_precedence(reason: str) -> None:
    assert (
        _status(refusal_reason=reason, has_norms_conflict=True)
        == AnswerStatus.NOT_FOUND
    )
    assert (
        _status(search_failed=True, has_norms_conflict=True) == AnswerStatus.NOT_FOUND
    )


def test_conflict_takes_precedence_over_incomplete_verification() -> None:
    assert (
        _status(has_norms_conflict=True, removed_numbers=True) == AnswerStatus.CONFLICT
    )


def test_verified_answer() -> None:
    assert _status() == AnswerStatus.ANSWERED
    assert _status(diagnostic=True, has_steps=True) == AnswerStatus.ANSWERED
    assert _status(diagnostic=True, has_manual_citations=False) == AnswerStatus.ANSWERED


def test_incomplete_answer() -> None:
    assert _status(removed_numbers=True) == AnswerStatus.PARTIAL
    assert _status(has_uncited_steps=True) == AnswerStatus.PARTIAL
    assert _status(has_manual_citations=False) == AnswerStatus.PARTIAL
    assert (
        _status(diagnostic=True, has_manual_citations=False, has_steps=True)
        == AnswerStatus.PARTIAL
    )
    assert (
        _status(diagnostic=True, has_manual_citations=False, removed_numbers=True)
        == AnswerStatus.PARTIAL
    )
