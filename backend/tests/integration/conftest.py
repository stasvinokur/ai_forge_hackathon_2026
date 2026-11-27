"""Фикстуры для запуска исходных приложений заглушек внутри процесса."""

import json
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI
from pydantic_settings import SettingsConfigDict

from mechanic.domain.models import Reference, TicketRequest, Urgency
from mechanic.infrastructure.settings import Settings

_MOCKS = Path(__file__).resolve().parents[3] / "mocks"


class _IntegrationSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)


@pytest.fixture(scope="module")
def settings(vehicles_data_path: Path) -> Settings:
    return _IntegrationSettings(
        mock_ml_url="http://mock-ml",
        mock_toir_url="http://mock-toir",
        vehicles_path=vehicles_data_path,
    )


@pytest.fixture(scope="module")
def raw_vehicles(settings: Settings) -> list[dict[str, Any]]:
    return json.loads(settings.vehicles_path.read_text(encoding="utf-8"))["vehicles"]


def _load_mock(name: str, data_path: Path) -> FastAPI:
    path = _MOCKS / name / "app.py"
    if not path.is_file():
        pytest.skip("Заглушки вне Git. Загрузите материалы: make materials")
    spec = spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "dont_write_bytecode", True)
        patch.setenv("MOCK_DATA_PATH", str(data_path))
        spec.loader.exec_module(module)
    return cast(FastAPI, module.app)


@pytest.fixture(scope="module")
def mock_ml_app(settings: Settings) -> FastAPI:
    return _load_mock("mock_ml", settings.vehicles_path)


@pytest.fixture(scope="module")
def mock_toir_app(settings: Settings) -> FastAPI:
    return _load_mock("mock_toir", settings.vehicles_path)


@pytest.fixture
def ticket_request() -> TicketRequest:
    return TicketRequest(
        vehicle_id="M333YK47",
        session_id="S-0005",
        anomaly_type="F08",
        conclusion="Признаки нарушения топливоподачи",
        urgency=Urgency.MEDIUM,
        operations=("Проверить форсунки",),
        spare_parts=(),
        references=(Reference(manual="236.01.01 РК", pdf_page=28),),
    )
