from pathlib import Path

from fastapi.testclient import TestClient
from pydantic_settings import SettingsConfigDict

from mechanic.bootstrap import build_app
from mechanic.infrastructure.settings import Settings


class LocalSettings(Settings):
    model_config = SettingsConfigDict(env_file=None)


def test_health(tmp_path: Path) -> None:
    app = build_app(
        LocalSettings(
            database_path=tmp_path / "health.sqlite",
            auth_secret=None,
            mechanic_password=None,
            chief_password=None,
        )
    )
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
