"""Ошибки портов, доступные сценариям без импорта адаптеров."""


class NotFound(LookupError):
    """Машина или проверка не найдена."""


class ExternalServiceError(RuntimeError):
    """Внешний сервис недоступен или вернул ошибку."""


class ContractError(ExternalServiceError):
    """Запрос или ответ не соответствует контракту сервиса."""


class LegacySchemaError(ContractError):
    """Сервис отклонил заявку по прежней схеме."""


class EncodingError(ContractError):
    """Ошибка чтения данных в UTF-8."""


class InvalidCredentials(ValueError):
    """Неверный логин или пароль."""


class AuthUnavailable(RuntimeError):
    """Не удалось проверить или выдать сессию."""


class DraftConflict(ValueError):
    """Ревизия устарела или отправка заявки по проверке уже начата."""


class InspectionConflict(ValueError):
    """Осмотр нельзя подтвердить при неприменимом коде."""


class MarketOfferError(ValueError):
    """Обозначение или предложение недоступно для запрошенной операции."""


class MarketOfferConflict(ValueError):
    """Предложение в кэше изменилось после показа."""

    def __init__(self, detail: str, current_price_rub: float | None) -> None:
        super().__init__(detail)
        self.current_price_rub = current_price_rub


class PricesUnavailable(RuntimeError):
    """Индекс цен ЕИС недоступен."""


UNKNOWN_TICKET_MESSAGE = "Результат отправки неизвестен, проверьте в ТОиР"
