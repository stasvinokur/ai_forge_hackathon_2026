"""Клиент Mock ТОиР."""

from typing import Literal

import httpx

from mechanic.application.errors import ContractError, ExternalServiceError
from mechanic.domain.models import Ticket, TicketRequest, TicketState
from mechanic.infrastructure.http._response import parse_response


class ToirHttpClient:
    """Клиент с base_url из Settings.mock_toir_url."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def create_ticket(
        self, request: TicketRequest
    ) -> Ticket | Literal[TicketState.UNKNOWN]:
        try:
            response = await self._client.post(
                "/tickets",
                json=request.model_dump(mode="json"),
                timeout=5.0,
                follow_redirects=False,
            )
        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.PoolTimeout,
            httpx.UnsupportedProtocol,
        ):
            raise ExternalServiceError("Сервис ТОиР недоступен.") from None
        except httpx.RequestError:
            return TicketState.UNKNOWN

        # Ошибка сервера может возникнуть уже после сохранения заявки.
        if response.status_code != 201 and not response.is_client_error:
            return TicketState.UNKNOWN
        try:
            ticket = parse_response(response, Ticket, status=201, service="Сервис ТОиР")
        except ContractError:
            if response.status_code == 201:
                return TicketState.UNKNOWN
            raise
        if "status" not in ticket.model_fields_set:
            return TicketState.UNKNOWN
        return ticket
