"""Вердикт проверки и распределение машин по состоянию."""

from enum import StrEnum

from pydantic import BaseModel

from mechanic.domain.models import (
    AnomalyCode,
    Diagnosis,
    DiagnosisStatus,
    DiagnosticSession,
    Probability,
    SignalQuality,
    Vehicle,
    Verdict,
    VerdictColor,
)
from mechanic.domain.rules.applicability import (
    ApplicabilityMatrix,
    check_applicability,
    inapplicable_code_message,
)

_REPEAT_CHECK = "Запись непригодна для проверки. Повторите запись."
RERECORD_RECOMMENDATION = "Сначала повторите запись. Осмотр узла по-прежнему доступен."
_WEAK_SIGNAL = (
    "Проверка показала слабое отклонение. Проследите за ним при следующей проверке."
)
_NORMAL = "Проверка не выявила отклонений."
_CHECK_ENGINE = "Проверьте карточку машины и комплектацию. Осмотрите узел по симптомам."


class TriageThresholds(BaseModel, frozen=True):
    preliminary_confidence: Probability
    rerecord_below: Probability
    grey_zone_score: Probability
    quarantine_confidence: Probability
    critical_score: Probability
    repeat_score: Probability
    critical_codes: frozenset[AnomalyCode]


class TriageStatus(StrEnum):
    NORMAL = "normal"
    ATTENTION = "attention"
    QUARANTINE = "quarantine"
    IN_REPAIR = "in_repair"


class ScoreTrend(BaseModel, frozen=True):
    previous_score: Probability
    current_score: Probability


class TriageResult(BaseModel, frozen=True):
    status: TriageStatus
    reason: str
    repeat_count: int = 0
    trend: ScoreTrend | None = None


def _in_grey_zone(diagnosis: Diagnosis, thresholds: TriageThresholds) -> bool:
    return (
        diagnosis.status == DiagnosisStatus.NORMAL
        and diagnosis.anomaly_score is not None
        and diagnosis.anomaly_score >= thresholds.grey_zone_score
    )


def assess_verdict(
    vehicle: Vehicle,
    diagnosis: Diagnosis,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
) -> Verdict:
    if diagnosis.vehicle_id != vehicle.vehicle_id:
        raise ValueError("Проверка относится к другой машине.")
    if (
        diagnosis.status == DiagnosisStatus.CHECK_FAILED
        or diagnosis.signal_quality == SignalQuality.BAD
    ):
        return Verdict(color=VerdictColor.GREY, reasons=(_REPEAT_CHECK,))

    rerecord = (
        diagnosis.confidence is not None
        and diagnosis.confidence < thresholds.rerecord_below
    )
    if diagnosis.status == DiagnosisStatus.ANOMALY:
        code = diagnosis.anomaly_type
        if code is None:
            return Verdict(
                color=VerdictColor.GREY, reasons=("В проверке нет кода отклонения.",)
            )
        applicability = check_applicability(vehicle.engine_model, code, matrix)
        if applicability is None:
            return Verdict(
                color=VerdictColor.YELLOW_PRELIMINARY,
                rerecord_recommended=rerecord,
                reasons=(
                    "В справочнике нет сведений об этом коде для двигателя машины.",
                    _CHECK_ENGINE,
                ),
            )
        if not applicability.applicable:
            return Verdict(
                color=VerdictColor.YELLOW_PRELIMINARY,
                rerecord_recommended=rerecord,
                reasons=(
                    "Код требует проверки.",
                    inapplicable_code_message(vehicle.engine_model, code),
                    applicability.reason,
                ),
                references=(applicability.ref,)
                if applicability.ref is not None
                else (),
            )

    preliminary_reasons = []
    if diagnosis.signal_quality == SignalQuality.WARNING:
        preliminary_reasons.append("В записи есть помехи.")
    if (
        rerecord
        or diagnosis.confidence is None
        or diagnosis.confidence < thresholds.preliminary_confidence
    ):
        preliminary_reasons.append("Проверка не даёт уверенного результата.")
    if preliminary_reasons:
        preliminary_reasons.append("Проверьте результат осмотром.")
        return Verdict(
            color=VerdictColor.YELLOW_PRELIMINARY,
            reasons=tuple(preliminary_reasons),
            rerecord_recommended=rerecord,
        )

    if diagnosis.status == DiagnosisStatus.NORMAL:
        reason = _WEAK_SIGNAL if _in_grey_zone(diagnosis, thresholds) else _NORMAL
        return Verdict(color=VerdictColor.GREEN, reasons=(reason,))
    return Verdict(
        color=VerdictColor.RED,
        reasons=("Проверка выявила отклонение. Осмотрите узел.",),
    )


def assess_triage(
    vehicle: Vehicle,
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    *,
    in_repair: bool = False,
) -> TriageResult:
    history = sorted(vehicle.sessions, key=lambda session: session.checked_at)
    if not history:
        if in_repair:
            return TriageResult(
                status=TriageStatus.IN_REPAIR, reason="Заявка на ремонт уже создана."
            )
        return TriageResult(
            status=TriageStatus.ATTENTION, reason="У машины ещё нет проверок."
        )

    latest = history[-1]
    earlier = [
        session for session in history[:-1] if session.checked_at < latest.checked_at
    ]
    repeats = [
        session
        for session in earlier
        if latest.status == DiagnosisStatus.ANOMALY
        and latest.anomaly_type is not None
        and session.status == DiagnosisStatus.ANOMALY
        and session.anomaly_type == latest.anomaly_type
    ]
    status, reason = _classify_latest(
        vehicle, latest, repeats, matrix, thresholds, in_repair
    )
    return TriageResult(
        status=status,
        reason=reason,
        repeat_count=len(repeats),
        trend=_observe_scores(latest, earlier),
    )


def _classify_latest(
    vehicle: Vehicle,
    latest: DiagnosticSession,
    repeats: list[DiagnosticSession],
    matrix: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    in_repair: bool,
) -> tuple[TriageStatus, str]:
    if in_repair:
        return TriageStatus.IN_REPAIR, "Заявка на ремонт уже создана."
    if latest.status == DiagnosisStatus.CHECK_FAILED:
        return TriageStatus.ATTENTION, _REPEAT_CHECK
    if _in_grey_zone(latest, thresholds):
        return TriageStatus.ATTENTION, _WEAK_SIGNAL
    if latest.status == DiagnosisStatus.NORMAL:
        return TriageStatus.NORMAL, _NORMAL

    code = latest.anomaly_type
    if code is None:
        return (
            TriageStatus.ATTENTION,
            "В проверке нет кода отклонения. Проверьте результат.",
        )
    applicability = check_applicability(vehicle.engine_model, code, matrix)
    if applicability is None:
        return (
            TriageStatus.ATTENTION,
            "Для этого двигателя код требует проверки по руководству.",
        )
    if not applicability.applicable:
        return (
            TriageStatus.ATTENTION,
            inapplicable_code_message(vehicle.engine_model, code),
        )

    score = latest.anomaly_score
    confidence = latest.confidence
    if (
        score is not None
        and confidence is not None
        and confidence >= thresholds.quarantine_confidence
    ):
        repeat_trend = _observe_scores(latest, repeats)
        if (
            repeat_trend
            and repeat_trend.previous_score < score
            and score >= thresholds.repeat_score
        ):
            before = str(repeat_trend.previous_score).replace(".", ",")
            after = str(score).replace(".", ",")
            reason = f"Код {code} повторился. Показатель вырос с {before} до {after}. Осмотрите узел."
            return TriageStatus.QUARANTINE, reason
        if code in thresholds.critical_codes and score >= thresholds.critical_score:
            return (
                TriageStatus.QUARANTINE,
                f"По коду {code} высокий показатель отклонения. Осмотрите узел.",
            )

    verdict = assess_verdict(vehicle, latest, matrix, thresholds)
    return TriageStatus.ATTENTION, " ".join(verdict.reasons)


def _observe_scores(
    latest: DiagnosticSession, earlier: list[DiagnosticSession]
) -> ScoreTrend | None:
    if latest.anomaly_score is None:
        return None
    for session in reversed(earlier):
        if session.anomaly_score is not None:
            return ScoreTrend(
                previous_score=session.anomaly_score, current_score=latest.anomaly_score
            )
    return None
