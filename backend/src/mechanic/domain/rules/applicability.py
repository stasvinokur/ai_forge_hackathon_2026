"""Применимость кода к двигателю из карточки машины."""

from collections.abc import Mapping

from pydantic import BaseModel

from mechanic.domain.models import ManualPage, NonEmptyText


class Applicability(BaseModel, frozen=True):
    applicable: bool
    reason: NonEmptyText
    ref: ManualPage | None = None


type ApplicabilityMatrix = Mapping[str, Mapping[str, Applicability]]

INAPPLICABLE_TICKET = "Заявка недоступна до уточнения данных"


def inapplicable_code_message(engine_model: str, anomaly_type: str) -> str:
    return (
        f"Код {anomaly_type} не соответствует двигателю {engine_model} по карточке машины — "
        "вероятная ошибка модели диагностики, а не диагноз. "
        "Нормативы и процедуры по этому коду не применяются. "
        "Повторите проверку или проведите дефектовку узла по симптомам."
    )


def check_applicability(
    engine_model: str, anomaly_type: str, matrix: ApplicabilityMatrix
) -> Applicability | None:
    """Возвращает None, когда для пары нет сведений в матрице."""
    return matrix.get(engine_model, {}).get(anomaly_type)
