"""Сборка, проверка и переходы состояния заявки."""

import re
from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel

from mechanic.domain.models import (
    AnomalyCode,
    Diagnosis,
    DiagnosisStatus,
    Evidence,
    NonEmptyText,
    Probability,
    TicketDraft,
    TicketRequest,
    TicketState,
    Urgency,
    Vehicle,
    Verdict,
    VerdictColor,
)
from mechanic.domain.parts import KitPart, has_part_number_shape
from mechanic.domain.rules.applicability import (
    INAPPLICABLE_TICKET,
    ApplicabilityMatrix,
    check_applicability,
)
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
_URGENCY_LEVELS = (Urgency.LOW, Urgency.MEDIUM, Urgency.HIGH)
_URGENCY_RECOMMENDATIONS = {
    Urgency.HIGH: "Рекомендуем дефектовку до выпуска в рейс.",
    Urgency.MEDIUM: "Рекомендуем дефектовку на ближайшем ТО, до него держите машину под наблюдением.",
    Urgency.LOW: "Рекомендуем осмотреть узел при следующей проверке.",
}


class TicketPolicyError(ValueError):
    """Нельзя оформить заявку или изменить её состояние."""


def missing_instruction_message(engine: str, code: str) -> str:
    return (
        "Заявка недоступна: в руководстве на этот двигатель не найдены ремонтные операции по коду. "
        "Выполните проверки по руководству и после осмотра уточните дефект и объём ремонта. "
        f"Передайте результат проверки: отклонение {code} на двигателе {engine}."
    )


class TicketBlockReason(StrEnum):
    CHECK_FAILED = "Сбой записи — заявка недоступна"
    NORMAL = "Значимых отклонений нет"
    INAPPLICABLE = (
        "Код не соответствует конструкции двигателя по карточке машины — вероятная ошибка модели "
        f"диагностики. {INAPPLICABLE_TICKET}"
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


class UrgencyPolicy(BaseModel, extra="forbid", frozen=True):
    base: dict[AnomalyCode, Urgency]
    raise_at: Probability
    lower_preliminary_below: Probability


def recommend_urgency(
    anomaly_type: str,
    rules: UrgencyPolicy,
    *,
    anomaly_score: float | None = None,
    preliminary: bool = False,
    saved_urgency: Urgency | None = None,
) -> UrgencyRule:
    base = rules.base.get(anomaly_type, Urgency.MEDIUM)
    index = _URGENCY_LEVELS.index(base)
    adjusted = index
    reason = f"Базово {base} по {anomaly_type}."
    if anomaly_score is not None:
        if anomaly_score >= rules.raise_at:
            adjusted = min(index + 1, len(_URGENCY_LEVELS) - 1)
        elif preliminary and anomaly_score < rules.lower_preliminary_below:
            adjusted = max(index - 1, 0)
        if adjusted != index:
            change = "поднято" if adjusted > index else "снижено"
            score = str(anomaly_score).replace(".", ",")
            reason = (
                f"Базово {base} по {anomaly_type}, {change} до {_URGENCY_LEVELS[adjusted]}: "
                f"уровень отклонения {score}."
            )
    urgency = _URGENCY_LEVELS[adjusted]
    if saved_urgency is not None and saved_urgency != urgency:
        urgency = saved_urgency
        reason = f"При создании черновика рекомендована срочность {urgency} по {anomaly_type}."
    return UrgencyRule(urgency=urgency, reason=f"{reason} {_URGENCY_RECOMMENDATIONS[urgency]}")


def _eligible_verdict(
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    inspection_confirmed: bool,
) -> Verdict:
    if diagnosis.vehicle_id != vehicle.vehicle_id:
        raise TicketPolicyError("Проверка относится к другой машине.")
    verdict = assess_verdict(vehicle, diagnosis, matrix, thresholds)
    allowed, reason = ticket_availability(
        vehicle, diagnosis, verdict, matrix, inspection_confirmed=inspection_confirmed
    )
    if not allowed:
        raise TicketPolicyError(reason)
    return verdict


def build_ticket_request(
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    *,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    urgency_rules: UrgencyPolicy,
    cited_evidence: Sequence[Evidence],
    conclusion: str,
    operations: Sequence[str],
    spare_parts: Sequence[str] = (),
    kit: Sequence[KitPart] = (),
    inspection_confirmed: bool = False,
) -> TicketRequest:
    """Собирает поля заявки из диагноза, правил и выбранных источников."""
    verdict = _eligible_verdict(vehicle, diagnosis, matrix, thresholds, inspection_confirmed)
    code = diagnosis.anomaly_type
    assert code is not None
    references = tuple(
        dict.fromkeys(ref for chunk in cited_evidence for ref in chunk.references)
    )
    if not references:
        raise TicketPolicyError(missing_instruction_message(vehicle.engine_model, code))
    request = TicketRequest(
        vehicle_id=diagnosis.vehicle_id,
        session_id=diagnosis.session_id,
        anomaly_type=code,
        conclusion=conclusion,
        urgency=recommend_urgency(
            code,
            urgency_rules,
            anomaly_score=diagnosis.anomaly_score,
            preliminary=verdict.color == VerdictColor.YELLOW_PRELIMINARY,
        ).urgency,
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
    urgency_rules: UrgencyPolicy,
    cited_evidence: Sequence[Evidence],
    inspection_confirmed: bool = False,
    urgency_override: Urgency | None = None,
    recommended_urgency: Urgency | None = None,
    kit: Sequence[KitPart] = (),
) -> None:
    """Проверяет данные сохранённого черновика перед отправкой."""
    verdict = _eligible_verdict(vehicle, diagnosis, matrix, thresholds, inspection_confirmed)
    code = diagnosis.anomaly_type
    if (request.vehicle_id, request.session_id) != (
        diagnosis.vehicle_id,
        diagnosis.session_id,
    ):
        raise TicketPolicyError("Заявка относится к другой машине или проверке.")
    if request.anomaly_type != code:
        raise TicketPolicyError("Код в заявке не совпадает с кодом в проверке.")
    expected_urgency = urgency_override or recommended_urgency or recommend_urgency(
        request.anomaly_type,
        urgency_rules,
        anomaly_score=diagnosis.anomaly_score,
        preliminary=verdict.color == VerdictColor.YELLOW_PRELIMINARY,
    ).urgency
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
