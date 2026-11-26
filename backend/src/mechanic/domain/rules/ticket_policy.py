"""Сборка, проверка и переходы состояния заявки."""

import re
from collections.abc import Mapping, Sequence
from enum import StrEnum

from pydantic import BaseModel

from mechanic.domain.models import (
    Diagnosis,
    DiagnosisStatus,
    Evidence,
    NonEmptyText,
    TicketDraft,
    TicketRequest,
    TicketState,
    Urgency,
    Vehicle,
    Verdict,
    VerdictColor,
)
from mechanic.domain.parts import KitPart, has_part_number_shape
from mechanic.domain.rules.applicability import ApplicabilityMatrix, check_applicability
from mechanic.domain.rules.injection import sanitize_external_text
from mechanic.domain.rules.numbers import extract_quantities
from mechanic.domain.rules.triage import TriageThresholds, assess_verdict

_TRANSITIONS = {
    TicketState.DRAFT: frozenset({TicketState.APPROVED}),
    TicketState.APPROVED: frozenset({TicketState.SENDING}),
    TicketState.SENDING: frozenset(
        {TicketState.CREATED, TicketState.FAILED, TicketState.UNKNOWN}
    ),
}
_COMPOUND_DESIGNATION = re.compile(
    r"(?:[a-zа-яё]+[ \t]+)?[^\W_]+(?:[-./][^\W_]+)+", re.IGNORECASE
)


class TicketPolicyError(ValueError):
    """Нельзя оформить заявку или изменить её состояние."""


class TicketBlockReason(StrEnum):
    CHECK_FAILED = "Сбой записи — заявка недоступна"
    NORMAL = "Значимых отклонений нет"
    INAPPLICABLE = (
        "Код не соответствует конструкции двигателя — заявка недоступна "
        "до решения главного механика"
    )
    INSPECTION_REQUIRED = "Подтвердите осмотр"


def ticket_availability(
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    verdict: Verdict,
    matrix: ApplicabilityMatrix,
    *,
    inspection_confirmed: bool,
) -> tuple[bool, TicketBlockReason | None]:
    if diagnosis.status == DiagnosisStatus.NORMAL:
        return False, TicketBlockReason.NORMAL
    if (
        diagnosis.status == DiagnosisStatus.CHECK_FAILED
        or verdict.color == VerdictColor.GREY
        or diagnosis.anomaly_type is None
    ):
        return False, TicketBlockReason.CHECK_FAILED
    applicability = check_applicability(
        vehicle.engine_model, diagnosis.anomaly_type, matrix
    )
    if applicability is not None and not applicability.applicable:
        return False, TicketBlockReason.INAPPLICABLE
    if verdict.color == VerdictColor.YELLOW_PRELIMINARY and not inspection_confirmed:
        return False, TicketBlockReason.INSPECTION_REQUIRED
    return True, None


class UrgencyRule(BaseModel, frozen=True):
    urgency: Urgency
    reason: NonEmptyText


def recommend_urgency(
    anomaly_type: str, rules: Mapping[str, UrgencyRule]
) -> UrgencyRule:
    return rules.get(anomaly_type) or UrgencyRule(
        urgency=Urgency.MEDIUM, reason="Для этого кода предусмотрена обычная срочность."
    )


def _eligible_code(
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    inspection_confirmed: bool,
) -> str:
    if diagnosis.vehicle_id != vehicle.vehicle_id:
        raise TicketPolicyError("Проверка относится к другой машине.")
    verdict = assess_verdict(vehicle, diagnosis, matrix, thresholds)
    allowed, reason = ticket_availability(
        vehicle, diagnosis, verdict, matrix, inspection_confirmed=inspection_confirmed
    )
    if not allowed:
        raise TicketPolicyError(reason)
    code = diagnosis.anomaly_type
    assert code is not None
    return code


def build_ticket_request(
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    *,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    urgency_rules: Mapping[str, UrgencyRule],
    cited_evidence: Sequence[Evidence],
    conclusion: str,
    operations: Sequence[str],
    spare_parts: Sequence[str] = (),
    kit: Sequence[KitPart] = (),
    inspection_confirmed: bool = False,
) -> TicketRequest:
    """Собирает поля заявки из диагноза, правил и выбранных источников."""
    code = _eligible_code(vehicle, diagnosis, matrix, thresholds, inspection_confirmed)
    references = tuple(
        dict.fromkeys(ref for chunk in cited_evidence for ref in chunk.references)
    )
    if not references:
        raise TicketPolicyError("Для заявки нужна ссылка на руководство.")
    request = TicketRequest(
        vehicle_id=diagnosis.vehicle_id,
        session_id=diagnosis.session_id,
        anomaly_type=code,
        conclusion=conclusion,
        urgency=recommend_urgency(code, urgency_rules).urgency,
        operations=tuple(operations),
        spare_parts=tuple(spare_parts),
        references=references,
    )
    _validate_sources(request, vehicle.engine_model, cited_evidence, kit)
    return request


def validate_ticket_request(
    request: TicketRequest,
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    *,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    urgency_rules: Mapping[str, UrgencyRule],
    cited_evidence: Sequence[Evidence],
    inspection_confirmed: bool = False,
    urgency_override: Urgency | None = None,
    kit: Sequence[KitPart] = (),
) -> None:
    """Проверяет данные сохранённого черновика перед отправкой."""
    code = _eligible_code(vehicle, diagnosis, matrix, thresholds, inspection_confirmed)
    if (request.vehicle_id, request.session_id) != (
        diagnosis.vehicle_id,
        diagnosis.session_id,
    ):
        raise TicketPolicyError("Заявка относится к другой машине или проверке.")
    if request.anomaly_type != code:
        raise TicketPolicyError("Код в заявке не совпадает с кодом в проверке.")
    expected_urgency = (
        urgency_override or recommend_urgency(code, urgency_rules).urgency
    )
    if request.urgency != expected_urgency:
        raise TicketPolicyError(
            "Срочность заявки не совпадает с согласованной срочностью черновика."
        )
    _validate_sources(request, vehicle.engine_model, cited_evidence, kit)


def _validate_sources(
    request: TicketRequest,
    engine: str,
    cited_evidence: Sequence[Evidence],
    kit: Sequence[KitPart],
) -> None:
    cited_refs = set(request.references)
    known_refs = {ref for chunk in cited_evidence for ref in chunk.references}
    if not cited_refs or not cited_refs <= known_refs:
        raise TicketPolicyError(
            "В заявке есть ссылка, которой нет среди выбранных фрагментов руководства."
        )
    selected = [
        chunk for chunk in cited_evidence if cited_refs.intersection(chunk.references)
    ]
    if any(engine not in chunk.engines for chunk in selected):
        raise TicketPolicyError(
            "Источник заявки не подтверждён для двигателя этой машины."
        )
    if supported_spare_parts(request.spare_parts, selected, kit=kit) != request.spare_parts:
        raise TicketPolicyError(
            "Обозначение запчасти не найдено в процитированных фрагментах руководства."
        )


def supported_spare_parts(
    designations: Sequence[str],
    cited_evidence: Sequence[Evidence],
    *,
    kit: Sequence[KitPart] = (),
) -> tuple[str, ...]:
    """Оставляет только обозначения, найденные среди процитированных строк."""
    if not designations:
        return ()
    texts = [
        (chunk, sanitize_external_text(chunk.text).text) for chunk in cited_evidence
    ]
    kit_parts = {part.designation: part for part in kit}
    supported = []
    for designation in designations:
        candidates = [text for _, text in texts]
        if not has_part_number_shape(designation):
            part = kit_parts.get(designation)
            if part is None:
                continue
            candidates = [
                text
                for chunk, text in texts
                if chunk.chunk_id == part.chunk_id
                and chunk.doc_id == part.doc_id
                and part.pdf_page in chunk.pdf_pages
            ]
        pattern = re.compile(
            rf"(?<!\w)(?<!\w[-‐‑‒–—−./]){re.escape(designation)}(?!\w|[-‐‑‒–—−./]\w)"
        )
        if any(_contains_designation(text, pattern) for text in candidates):
            supported.append(designation)
    return tuple(supported)


def _contains_designation(text: str, pattern: re.Pattern[str]) -> bool:
    quantities = extract_quantities(text)
    return any(
        all(
            match.end() <= number.start or match.start() >= number.end
            # Фрагмент составного артикула может выглядеть как величина: «06М».
            or (
                _COMPOUND_DESIGNATION.fullmatch(match[0]) is not None
                and match.start() <= number.start
                and number.end <= match.end()
                and (match.start(), match.end()) != (number.start, number.end)
            )
            for number in quantities
        )
        for match in pattern.finditer(text)
    )


def transition_ticket[Draft: TicketDraft](draft: Draft, state: TicketState) -> Draft:
    """Применяет очередной переход к неизменяемому снимку черновика."""
    if state not in _TRANSITIONS.get(draft.state, frozenset()):
        raise TicketPolicyError("Заявку нельзя перевести в выбранное состояние.")
    return draft.model_copy(update={"state": state})
