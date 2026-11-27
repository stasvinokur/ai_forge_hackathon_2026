import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from mechanic.domain.models import Vehicle
from mechanic.domain.rules.applicability import Applicability
from mechanic.domain.rules.triage import TriageThresholds

_INAPPLICABLE = {
    "ЯМЗ-236М2": {
        "F11": "В двигателе нет системы рециркуляции выхлопных газов.",
        "F14": "В двигателе нет цепи привода ГРМ.",
    },
    "ЯМЗ-536": {
        "F12": "У дизеля нет системы искрового зажигания.",
        "F13": "Этот двигатель работает на дизельном топливе.",
    },
    "ЗМЗ-5234.10": {
        "F08": "У бензинового двигателя нет дизельной топливной системы.",
        "F09": "У двигателя нет турбокомпрессора.",
    },
    "ЗМЗ-40905.10": {"F09": "У двигателя нет турбокомпрессора."},
    "ЗМЗ-40904.10": {
        "F08": "У бензинового двигателя нет дизельной топливной системы.",
        "F09": "У двигателя нет турбокомпрессора.",
    },
}


@pytest.fixture(scope="module")
def vehicles() -> dict[str, Vehicle]:
    data_path = Path(__file__).resolve().parents[3] / "mocks" / "data" / "vehicles.json"
    raw = json.loads(data_path.read_text(encoding="utf-8"))
    return {
        vehicle.vehicle_id: vehicle
        for vehicle in TypeAdapter(list[Vehicle]).validate_python(raw["vehicles"])
    }


@pytest.fixture(scope="module")
def matrix() -> dict[str, dict[str, Applicability]]:
    return {
        engine: {
            code: Applicability(
                applicable=code not in blocked,
                reason=blocked.get(code, "Узел есть у двигателя."),
            )
            for code in (f"F{number:02d}" for number in range(1, 15))
        }
        for engine, blocked in _INAPPLICABLE.items()
    }


@pytest.fixture(scope="module")
def thresholds() -> TriageThresholds:
    return TriageThresholds(
        rerecord_below=0.5,
        preliminary_confidence=0.6,
        grey_zone_score=0.3,
        quarantine_confidence=0.6,
        critical_score=0.8,
        repeat_score=0.85,
        critical_codes=frozenset({"F02", "F03", "F10", "F14"}),
    )
