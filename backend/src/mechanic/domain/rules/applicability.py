"""Применимость кода к двигателю из карточки машины."""

from collections.abc import Mapping

from pydantic import BaseModel

from mechanic.domain.models import ManualPage, NonEmptyText


class Applicability(BaseModel, frozen=True):
    applicable: bool
    reason: NonEmptyText
    ref: ManualPage | None = None


type ApplicabilityMatrix = Mapping[str, Mapping[str, Applicability]]


def check_applicability(
    engine_model: str, anomaly_type: str, matrix: ApplicabilityMatrix
) -> Applicability | None:
    """Возвращает None, когда для пары нет сведений в матрице."""
    return matrix.get(engine_model, {}).get(anomaly_type)
