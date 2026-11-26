import json
import re

import httpx
import pytest
from fastapi import FastAPI

from mechanic.application.errors import (
    ContractError,
    EncodingError,
    ExternalServiceError,
    LegacySchemaError,
    NotFound,
)
from mechanic.application.ports import ToirPort
from mechanic.domain.models import Ticket, TicketRequest, TicketState
from mechanic.infrastructure.http.toir import ToirHttpClient
from mechanic.infrastructure.settings import Settings


@pytest.mark.asyncio
async def test_create_ticket_sends_v6_fields_in_utf8(
    mock_toir_app: FastAPI, settings: Settings, ticket_request: TicketRequest
) -> None:
    requests: list[httpx.Request] = []

    async def record_request(request: httpx.Request) -> None:
        requests.append(request)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_toir_app),
        base_url=settings.mock_toir_url,
        event_hooks={"request": [record_request]},
    ) as client:
        adapter: ToirPort = ToirHttpClient(client)
        ticket = await adapter.create_ticket(ticket_request)

    assert isinstance(ticket, Ticket)
    assert re.fullmatch(r"TKT-[0-9]{4,}", ticket.ticket_id)
    assert ticket.status == "created"
    (sent,) = requests
    assert sent.method == "POST"
    assert sent.url.path == "/tickets"
    assert sent.headers["content-type"] == "application/json"
    assert "Проверить форсунки".encode() in sent.content
    assert json.loads(sent.content.decode("utf-8")) == {
        "vehicle_id": "M333YK47",
        "session_id": "S-0005",
        "anomaly_type": "F08",
        "conclusion": "Признаки нарушения топливоподачи",
        "urgency": "medium",
        "operations": ["Проверить форсунки"],
        "spare_parts": [],
        "references": [{"manual": "236.01.01 РК", "pdf_page": 28}],
    }


@pytest.mark.asyncio
async def test_create_ticket_rejects_session_from_another_vehicle(
    mock_toir_app: FastAPI, settings: Settings, ticket_request: TicketRequest
) -> None:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_toir_app),
        base_url=settings.mock_toir_url,
    ) as client:
        with pytest.raises(NotFound):
            await ToirHttpClient(client).create_ticket(
                ticket_request.model_copy(update={"session_id": "S-0001"})
            )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "error"),
    [
        pytest.param(b'{"operations":[]}', ContractError, id="422"),
        pytest.param(b'{"fault_id":"F08"}', LegacySchemaError, id="418-ticket"),
        pytest.param(
            b'{"references":[{"document":"manual","page":1}]}',
            LegacySchemaError,
            id="418-reference",
        ),
        pytest.param(b"\xff", EncodingError, id="400"),
    ],
)
async def test_create_ticket_maps_mock_validation_errors(
    mock_toir_app: FastAPI,
    settings: Settings,
    ticket_request: TicketRequest,
    body: bytes,
    error: type[ContractError],
) -> None:
    # Искажаем тело на границе транспорта, сохраняя валидную доменную модель.
    attempts = 0

    class InvalidBodyTransport(httpx.ASGITransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            return await super().handle_async_request(
                httpx.Request(
                    request.method,
                    request.url,
                    content=body,
                    headers={"Content-Type": "application/json"},
                )
            )

    async with httpx.AsyncClient(
        transport=InvalidBodyTransport(app=mock_toir_app),
        base_url=settings.mock_toir_url,
    ) as client:
        with pytest.raises(error) as raised:
            await ToirHttpClient(client).create_ticket(ticket_request)

    assert type(raised.value) is error
    assert attempts == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("read_error", [httpx.ReadTimeout, httpx.ReadError])
async def test_create_ticket_lost_response_is_unknown_without_retry(
    mock_toir_app: FastAPI,
    settings: Settings,
    ticket_request: TicketRequest,
    read_error: type[httpx.RequestError],
) -> None:
    posts = 0

    async def lose_ticket_response(response: httpx.Response) -> None:
        nonlocal posts
        if response.request.method == "POST":
            posts += 1
            assert response.status_code == 201
            raise read_error("Ответ ТОиР потерян", request=response.request)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mock_toir_app),
        base_url=settings.mock_toir_url,
        event_hooks={"response": [lose_ticket_response]},
    ) as client:
        before = (await client.get("/health")).json()["tickets"]
        result = await ToirHttpClient(client).create_ticket(ticket_request)
        after = (await client.get("/health")).json()["tickets"]

    assert result is TicketState.UNKNOWN
    assert posts == 1
    assert after == before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "body"),
    [
        (201, b"{"),
        (201, b"\xff"),
        (201, b'{"ticket_id":"TKT-0001"}'),
        (201, b'{"status":"created"}'),
        (503, b""),
    ],
)
async def test_create_ticket_invalid_confirmation_is_unknown_without_retry(
    mock_toir_app: FastAPI,
    settings: Settings,
    ticket_request: TicketRequest,
    status: int,
    body: bytes,
) -> None:
    posts = 0

    class BrokenResponseTransport(httpx.ASGITransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            nonlocal posts
            response = await super().handle_async_request(request)
            if request.method != "POST":
                return response
            posts += 1
            assert response.status_code == 201
            await response.aclose()
            return httpx.Response(status, content=body)

    async with httpx.AsyncClient(
        transport=BrokenResponseTransport(app=mock_toir_app),
        base_url=settings.mock_toir_url,
    ) as client:
        before = (await client.get("/health")).json()["tickets"]
        result = await ToirHttpClient(client).create_ticket(ticket_request)
        after = (await client.get("/health")).json()["tickets"]

    assert result is TicketState.UNKNOWN
    assert posts == 1
    assert after == before + 1


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout])
async def test_create_ticket_connection_failure_is_distinct_from_unknown(
    settings: Settings, ticket_request: TicketRequest, error: type[httpx.RequestError]
) -> None:
    posts = 0

    def fail_to_connect(request: httpx.Request) -> httpx.Response:
        nonlocal posts
        assert request.method == "POST"
        posts += 1
        raise error("Соединение не установлено", request=request)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fail_to_connect), base_url=settings.mock_toir_url
    ) as client:
        with pytest.raises(ExternalServiceError, match="ТОиР недоступен"):
            await ToirHttpClient(client).create_ticket(ticket_request)

    assert posts == 1
