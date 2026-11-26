"""Маршруты главного механика для затрат, прайса и выгрузки НМЦК."""

import csv
from io import StringIO
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request, Response

from mechanic.application.use_cases.costs import CostsOverview, CostsService, PartPrice
from mechanic.domain.models import NonEmptyText, Role, User
from mechanic.domain.prices import FleetPrice, FleetPriceInput
from mechanic.presentation.api.auth import AuthErrorResponse, require_role

_chief = Depends(require_role(Role.CHIEF))
router = APIRouter(
    prefix="/api",
    tags=["Затраты и закупка"],
    dependencies=[_chief],
    responses={
        401: {"model": AuthErrorResponse, "description": "Требуется вход"},
        403: {
            "model": AuthErrorResponse,
            "description": "Требуется согласие или доступ",
        },
        422: {"model": AuthErrorResponse, "description": "Некорректные данные запроса"},
    },
)
ChiefUser = Annotated[User, _chief]

_METHOD = "метод сопоставимых рыночных цен, Приказ Минэкономразвития № 567"
_EXECUTION_NOTE = "для прекращённых контрактов проверьте исполнение позиции по карточке ЕИС"
_PRICES_UNAVAILABLE = {"model": AuthErrorResponse, "description": "Цены ЕИС недоступны"}
type CsvValue = str | int | float | None


def _get_service(request: Request) -> CostsService:
    return cast(CostsService, request.app.state.costs)


Service = Annotated[CostsService, Depends(_get_service)]


@router.get(
    "/costs",
    summary="Затраты по заявкам и сводная закупка",
    responses={503: _PRICES_UNAVAILABLE},
)
def costs(service: Service) -> CostsOverview:
    return service.overview()


@router.put("/prices/{designation}", summary="Сохранить цену в прайсе парка")
def put_price(
    designation: NonEmptyText, body: FleetPriceInput, user: ChiefUser, service: Service
) -> FleetPrice:
    return service.save_price(designation, body, login=user.login)


@router.delete(
    "/prices/{designation}", status_code=204, summary="Удалить цену из прайса парка"
)
def delete_price(designation: NonEmptyText, user: ChiefUser, service: Service) -> None:
    service.delete_price(designation, login=user.login)


def _csv_cell(value: CsvValue) -> str | int:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.2f}".replace(".", ",")
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _price_cells(price: PartPrice) -> tuple[CsvValue, ...]:
    if price.source == "none":
        return None, None, None, None, None, None, None, "нет данных ЕИС"

    saved = price.fleet_price
    if saved is not None:
        label = (
            "цена поставщика (интернет)" if saved.source == "internet" else "цена парка"
        )
        source = " — ".join(filter(None, (label, saved.supplier, saved.source_url)))
        return price.unit, price.unit_price, None, None, None, None, None, source

    contracts = dict.fromkeys(
        (contract.eis_url, contract.execution) for contract in price.contracts
    )
    links = " ".join(url for url, _ in contracts)
    execution = ", ".join(status for _, status in contracts)
    execution_note = (
        f"; {_EXECUTION_NOTE}"
        if any(status == "прекращено" for _, status in contracts)
        else ""
    )
    if price.source == "eis_reference":
        contract_label = (
            "контракту" if price.n % 10 == 1 and price.n % 100 != 11 else "контрактам"
        )
        note = (
            f"НМЦК не рассчитана: {price.reason}; ориентир "
            f"{_csv_cell(price.unit_price)} ₽ по {price.n} {contract_label}"
            f"{execution_note}"
        )
        return price.unit, None, None, price.n, note, links, execution, "ориентир ЕИС"

    source = "ЕИС по артикулу" if price.source == "eis" else "ЕИС по аналогам"
    return (
        price.unit,
        price.unit_price,
        price.v_percent,
        price.n,
        _METHOD + execution_note,
        links,
        execution,
        source,
    )


@router.get(
    "/costs/nmck.csv",
    summary="Скачать обоснование НМЦК",
    response_class=Response,
    responses={
        200: {
            "headers": {"Content-Disposition": {"schema": {"type": "string"}}},
            "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
        },
        503: _PRICES_UNAVAILABLE,
    },
)
def nmck_csv(service: Service) -> Response:
    buffer = StringIO(newline="")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        (
            "Артикул",
            "Наименование",
            "Количество",
            "Единица",
            "Средняя цена",
            "V %",
            "n",
            "Метод",
            "Ссылки на карточки ЕИС",
            "Исполнение",
            "Источник цены",
        )
    )
    for line in service.overview().purchase:
        for price, qty in line.quantities_by_price:
            cells = (line.designation, line.name, qty, *_price_cells(price))
            writer.writerow(_csv_cell(value) for value in cells)
    return Response(
        buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="nmck.csv"'},
    )
