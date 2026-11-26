"""Клиент Mock ML."""

import httpx

from mechanic.application.errors import ContractError, ExternalServiceError
from mechanic.domain.models import Diagnosis
from mechanic.infrastructure.http._response import parse_response


class MlHttpClient:
    """Клиент с base_url из Settings.mock_ml_url."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def diagnose(self, vehicle_id: str, session_id: str) -> Diagnosis:
        payload = {"vehicle_id": vehicle_id, "session_id": session_id}
        for attempt in range(2):
            try:
                response = await self._client.post(
                    "/diagnose", json=payload, timeout=5.0, follow_redirects=False
                )
            except httpx.RequestError:
                continue
            if response.is_server_error and attempt == 0:
                continue

            diagnosis = parse_response(
                response, Diagnosis, status=200, service="Сервис диагностики"
            )
            if (diagnosis.vehicle_id, diagnosis.session_id) != (vehicle_id, session_id):
                raise ContractError(
                    "Сервис диагностики вернул результат другой проверки."
                )
            return diagnosis

        raise ExternalServiceError("Сервис диагностики недоступен.")
