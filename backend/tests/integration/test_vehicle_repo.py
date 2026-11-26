from typing import Any

import pytest

from mechanic.application.errors import NotFound
from mechanic.application.ports import VehicleRepo
from mechanic.infrastructure.data.vehicles import JsonVehicleRepo
from mechanic.infrastructure.settings import Settings


def test_repo_loads_vehicle_cards_and_history(
    settings: Settings, raw_vehicles: list[dict[str, Any]]
) -> None:
    repo: VehicleRepo = JsonVehicleRepo(settings.vehicles_path)
    vehicles = repo.list_vehicles()

    assert len(vehicles) == 50
    assert [vehicle.model_dump(mode="json") for vehicle in vehicles] == raw_vehicles
    for vehicle in vehicles:
        assert repo.get_vehicle(vehicle.vehicle_id) == vehicle
    with pytest.raises(NotFound):
        repo.get_vehicle("NOPE")
