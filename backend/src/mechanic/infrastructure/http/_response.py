"""Проверка HTTP-ответов Mock ML и Mock ТОиР."""

import httpx
from pydantic import BaseModel, ValidationError

from mechanic.application.errors import (
    ContractError,
    EncodingError,
    ExternalServiceError,
    LegacySchemaError,
    NotFound,
)

_HTTP_ERRORS = {
    400: (EncodingError, "Сервис не смог прочитать данные запроса в UTF-8."),
    404: (NotFound, "Машина или проверка для этой машины не найдена."),
    418: (LegacySchemaError, "Сервис отклонил заявку по прежней схеме."),
    422: (ContractError, "Сервис отклонил данные запроса по схеме."),
}


def parse_response[Model: BaseModel](
    response: httpx.Response, model: type[Model], *, status: int, service: str
) -> Model:
    if response.status_code in _HTTP_ERRORS:
        error, message = _HTTP_ERRORS[response.status_code]
        raise error(message)
    if response.is_error:
        raise ExternalServiceError(
            f"{service} вернул ошибку HTTP {response.status_code}."
        )
    if response.status_code != status:
        raise ContractError(
            f"{service} вернул неожиданный статус HTTP {response.status_code}."
        )

    try:
        body = response.content.decode("utf-8")
    except UnicodeDecodeError:
        raise EncodingError(f"{service} вернул ответ в другой кодировке.") from None
    try:
        return model.model_validate_json(body, strict=True)
    except ValidationError:
        raise ContractError(
            f"Ответ сервиса не соответствует контракту ({service})."
        ) from None
