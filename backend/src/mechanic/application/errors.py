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
    """Вход недоступен без настроенного издателя сессий."""


class DraftConflict(ValueError):
    """Ревизия устарела или отправка заявки по проверке уже начата."""


class InspectionConflict(ValueError):
    """Осмотр нельзя подтвердить при неприменимом коде."""


UNKNOWN_TICKET_MESSAGE = "Результат отправки неизвестен, проверьте в ТОиР"
