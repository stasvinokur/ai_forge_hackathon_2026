from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from mechanic.application.errors import ContractError, ExternalServiceError, NotFound
from mechanic.application.ports import DiagnosticsPort
from mechanic.infrastructure.http.ml import MlHttpClient
from mechanic.infrastructure.settings import Settings


@pytest.mark.asyncio
async def test_diagnose_matches_every_session(
    mock_ml_app: FastAPI, settings: Settings, raw_vehicles: list[dict[str, Any]]
) -> None:
    sessions = [
        (vehicle["vehicle_id"], session)
        for vehicle in raw_vehicles
        for session in vehicle["sessions"]
    ]
    assert len(sessions) == 195

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_ml_app), base_url=settings.mock_ml_url
    ) as client:
        adapter: DiagnosticsPort = MlHttpClient(client)
        for vehicle_id, session in sessions:
            diagnosis = await adapter.diagnose(vehicle_id, session["session_id"])
            expected = {
                key: value for key, value in session.items() if key != "checked_at"
            }
            assert diagnosis.model_dump(mode="json") == expected, session["session_id"]


@pytest.mark.asyncio
async def test_diagnose_maps_client_errors_without_retry(
    mock_ml_app: FastAPI, settings: Settings
) -> None:
    statuses: list[int] = []

    async def record_status(response: httpx.Response) -> None:
        statuses.append(response.status_code)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_ml_app),
        base_url=settings.mock_ml_url,
        event_hooks={"response": [record_status]},
    ) as client:
        adapter = MlHttpClient(client)
        with pytest.raises(NotFound):
            await adapter.diagnose("M333YK47", "S-0001")
        with pytest.raises(ContractError):
            await adapter.diagnose("M333YK47", "")

    assert statuses == [404, 422]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["timeout", "http_503"])
@pytest.mark.parametrize("failures", [1, 2])
async def test_diagnose_retries_transient_failure_once(
    mock_ml_app: FastAPI, settings: Settings, failure: str, failures: int
) -> None:
    attempts = 0

    class FailingTransport(httpx.ASGITransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            if attempts <= failures:
                if failure == "timeout":
                    raise httpx.ReadTimeout("Таймаут диагностики", request=request)
                return httpx.Response(503)
            return await super().handle_async_request(request)

    async with httpx.AsyncClient(
        transport=FailingTransport(app=mock_ml_app), base_url=settings.mock_ml_url
    ) as client:
        adapter = MlHttpClient(client)
        if failures == 1:
            diagnosis = await adapter.diagnose("M333YK47", "S-0005")
            assert diagnosis.anomaly_type == "F08"
        else:
            with pytest.raises(ExternalServiceError):
                await adapter.diagnose("M333YK47", "S-0005")

    assert attempts == 2
