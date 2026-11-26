"""Карточки ТС и история проверок из файла автопарка."""

import json
from pathlib import Path

from pydantic import TypeAdapter

from mechanic.application.errors import NotFound
from mechanic.domain.models import Vehicle


class JsonVehicleRepo:
    """Загружает снимок автопарка из Settings.vehicles_path."""

    def __init__(self, vehicles_path: Path) -> None:
        data = json.loads(vehicles_path.read_text(encoding="utf-8"))
        vehicles = TypeAdapter(list[Vehicle]).validate_python(data["vehicles"])
        self._vehicles = {vehicle.vehicle_id: vehicle for vehicle in vehicles}

    def list_vehicles(self) -> tuple[Vehicle, ...]:
        return tuple(self._vehicles.values())

    def get_vehicle(self, vehicle_id: str) -> Vehicle:
        try:
            return self._vehicles[vehicle_id]
        except KeyError:
            raise NotFound("Машина не найдена.") from None
