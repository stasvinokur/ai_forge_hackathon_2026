"""Проверка выбранной сессии по карточке машины."""

from mechanic.application.errors import NotFound
from mechanic.application.ports import VehicleRepo
from mechanic.domain.models import DiagnosticSession, Vehicle

_CHECK_NOT_FOUND = "Проверка не найдена для этой машины."


def resolve_check(
    vehicles: VehicleRepo, vehicle_id: str, session_id: str
) -> tuple[Vehicle, DiagnosticSession]:
    try:
        vehicle = vehicles.get_vehicle(vehicle_id)
    except NotFound:
        raise NotFound(_CHECK_NOT_FOUND) from None
    for check in vehicle.sessions:
        if check.session_id == session_id:
            return vehicle, check
    raise NotFound(_CHECK_NOT_FOUND)
