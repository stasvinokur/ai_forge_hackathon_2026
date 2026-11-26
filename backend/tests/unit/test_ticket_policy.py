from pathlib import Path

import pytest

from mechanic.domain.models import (
    Evidence,
    Reference,
    TicketDraft,
    TicketRequest,
    TicketState,
    Urgency,
    Vehicle,
)
from mechanic.domain.rules.applicability import ApplicabilityMatrix
from mechanic.domain.rules.ticket_policy import (
    TicketPolicyError,
    UrgencyRule,
    build_ticket_request,
    recommend_urgency,
    transition_ticket,
    validate_ticket_request,
)
from mechanic.domain.rules.triage import TriageThresholds
from mechanic.infrastructure.manual_pages import IndexedManualPages

_URGENCY = {
    code: UrgencyRule(
        urgency=Urgency.HIGH, reason="Требуется срочный осмотр двигателя."
    )
    for code in ("F01", "F02", "F03", "F14")
}
_URGENCY["F10"] = UrgencyRule(
    urgency=Urgency.LOW, reason="Проверку можно запланировать."
)

_EVIDENCE = Evidence(
    chunk_id="pressure",
    doc_id="yamz-236m2-re",
    designation="236-3902150-Б РЭ",
    pdf_pages=(19,),
    engines=("ЯМЗ-236М2",),
    text="Проверьте давление масла. Обозначение датчика 236-3810010-А. Момент затяжки 12 Н·м.",
)


@pytest.fixture(scope="module")
def yamz536_cooling() -> Evidence:
    root = Path(__file__).resolve().parents[3]
    pages = IndexedManualPages(
        root / "data/index/chunks.jsonl", root / "config/manuals.yaml"
    )
    return next(
        chunk
        for chunk in pages.read_page("yamz536_re", 116, "ЯМЗ-536")
        if "элементу ЖМТ и омывает" in chunk.text
    )


@pytest.fixture
def request_payload(
    vehicles: dict[str, Vehicle],
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
) -> TicketRequest:
    vehicle = vehicles["T792HO98"]
    return build_ticket_request(
        vehicle,
        vehicle.sessions[-1],
        matrix=matrix,
        thresholds=thresholds,
        urgency_rules=_URGENCY,
        cited_evidence=(_EVIDENCE,),
        conclusion="Низкое давление масла",
        operations=("Измерить давление масла.",),
        spare_parts=("236-3810010-А",),
    )


def test_request_serializes_exact_toir_contract(request_payload: TicketRequest) -> None:
    assert request_payload.model_dump(mode="json") == {
        "vehicle_id": "T792HO98",
        "session_id": "S-0043",
        "anomaly_type": "F02",
        "conclusion": "Низкое давление масла",
        "urgency": "high",
        "operations": ["Измерить давление масла."],
        "spare_parts": ["236-3810010-А"],
        "references": [{"manual": "236-3902150-Б РЭ", "pdf_page": 19}],
    }


@pytest.mark.parametrize("code", ["F01", "F02", "F03", "F14"])
def test_configured_high_urgency(code: str) -> None:
    assert recommend_urgency(code, _URGENCY).urgency == Urgency.HIGH


def test_low_and_default_urgency() -> None:
    assert recommend_urgency("F10", _URGENCY).urgency == Urgency.LOW
    assert recommend_urgency("F05", _URGENCY).urgency == Urgency.MEDIUM


@pytest.mark.parametrize(
    ("session_index", "error"),
    [(0, "Значимых отклонений нет"), (-1, "Сбой записи — заявка недоступна")],
)
def test_ticket_blocked_for_normal_and_failed_checks(
    vehicles: dict[str, Vehicle],
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    session_index: int,
    error: str,
) -> None:
    vehicle = vehicles["P456AT178"]
    with pytest.raises(TicketPolicyError, match=error):
        build_ticket_request(
            vehicle,
            vehicle.sessions[session_index],
            matrix=matrix,
            thresholds=thresholds,
            urgency_rules=_URGENCY,
            cited_evidence=(_EVIDENCE,),
            conclusion="Проверить давление масла.",
            operations=("Измерить давление масла.",),
            inspection_confirmed=True,
        )


@pytest.mark.parametrize(
    "test_case",
    ["wrong_code", "fake_ref", "uncited_part", "partial_part", "number_as_part", "word_as_part"],
)
def test_ticket_rejects_fields_without_support(
    request_payload: TicketRequest,
    vehicles: dict[str, Vehicle],
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    test_case: str,
) -> None:
    overrides = {
        "wrong_code": ({"anomaly_type": "F03"}, "Код в заявке не совпадает"),
        "fake_ref": (
            {"references": (Reference(manual=_EVIDENCE.designation, pdf_page=83),)},
            "В заявке есть ссылка",
        ),
        "uncited_part": (
            {"spare_parts": ("236-3810011-А",)},
            "Обозначение запчасти не найдено",
        ),
        "partial_part": (
            {"spare_parts": ("3810010",)},
            "Обозначение запчасти не найдено",
        ),
        "number_as_part": ({"spare_parts": ("12",)}, "Обозначение запчасти не найдено"),
        "word_as_part": (
            {"spare_parts": ("датчика",)},
            "Обозначение запчасти не найдено",
        ),
    }
    fields, error = overrides[test_case]
    vehicle = vehicles["T792HO98"]
    with pytest.raises(TicketPolicyError, match=error):
        validate_ticket_request(
            request_payload.model_copy(update=fields),
            vehicle,
            vehicle.sessions[-1],
            matrix=matrix,
            thresholds=thresholds,
            urgency_rules=_URGENCY,
            cited_evidence=(_EVIDENCE,),
        )


@pytest.mark.parametrize("vehicle_id", ["O727CA198", "K961TH198", "T792HO98"])
def test_preliminary_ticket_requires_confirmed_inspection(
    vehicles: dict[str, Vehicle],
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    vehicle_id: str,
    yamz536_cooling: Evidence,
) -> None:
    vehicle = vehicles[vehicle_id]
    evidence = yamz536_cooling if vehicle_id == "O727CA198" else _EVIDENCE
    session = vehicle.sessions[-1]
    if vehicle_id == "T792HO98":
        session = session.model_copy(update={"confidence": 0.59})

    for confirmed in (False, True):
        if not confirmed:
            with pytest.raises(TicketPolicyError, match="Подтвердите осмотр"):
                build_ticket_request(
                    vehicle,
                    session,
                    matrix=matrix,
                    thresholds=thresholds,
                    urgency_rules=_URGENCY,
                    cited_evidence=(evidence,),
                    conclusion="Отклонение подтверждено при осмотре.",
                    operations=("Выполнить дефектовку.",),
                )
        else:
            request = build_ticket_request(
                vehicle,
                session,
                matrix=matrix,
                thresholds=thresholds,
                urgency_rules=_URGENCY,
                cited_evidence=(evidence,),
                conclusion="Отклонение подтверждено при осмотре.",
                operations=("Выполнить дефектовку.",),
                inspection_confirmed=True,
            )
            assert request.anomaly_type == session.anomaly_type
            assert not request.spare_parts


def test_ticket_rejects_source_of_other_engine_even_after_inspection(
    vehicles: dict[str, Vehicle],
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    yamz536_cooling: Evidence,
) -> None:
    vehicle = vehicles["O727CA198"]
    diagnosis = vehicle.sessions[-1]
    policy = {
        "matrix": matrix,
        "thresholds": thresholds,
        "urgency_rules": _URGENCY,
        "inspection_confirmed": True,
    }
    with pytest.raises(TicketPolicyError, match="двигателя этой машины"):
        build_ticket_request(
            vehicle,
            diagnosis,
            **policy,
            cited_evidence=(_EVIDENCE,),
            conclusion="Дефект подтверждён при осмотре.",
            operations=("Осмотреть систему охлаждения.",),
        )
    request = build_ticket_request(
        vehicle,
        diagnosis,
        **policy,
        cited_evidence=(yamz536_cooling,),
        conclusion="Дефект подтверждён при осмотре.",
        operations=("Осмотреть систему охлаждения.",),
    )
    assert request.references == yamz536_cooling.references
    with pytest.raises(TicketPolicyError, match="двигателя этой машины"):
        validate_ticket_request(
            request.model_copy(update={"references": _EVIDENCE.references}),
            vehicle,
            diagnosis,
            **policy,
            cited_evidence=(_EVIDENCE,),
        )


@pytest.mark.parametrize(
    "end_state", [TicketState.CREATED, TicketState.FAILED, TicketState.UNKNOWN]
)
def test_ticket_requires_approval_and_terminal_state_cannot_resend(
    request_payload: TicketRequest, end_state: TicketState
) -> None:
    draft = TicketDraft(draft_id="draft-1", payload=request_payload)
    with pytest.raises(TicketPolicyError):
        transition_ticket(draft, TicketState.SENDING)
    approved = transition_ticket(draft, TicketState.APPROVED)
    sending = transition_ticket(approved, TicketState.SENDING)
    result = transition_ticket(sending, end_state)
    assert result.state == end_state
    assert result.payload == request_payload
    with pytest.raises(TicketPolicyError):
        transition_ticket(result, TicketState.SENDING)
