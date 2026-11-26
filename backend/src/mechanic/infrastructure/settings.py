"""Настройки бэкенда из окружения и корневого .env."""

from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    """Адреса сервисов, параметры моделей и учётные данные."""

    model_config = SettingsConfigDict(
        env_file=_REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    mock_ml_url: str = "http://localhost:8001"
    mock_toir_url: str = "http://localhost:8002"
    vehicles_path: Path = Path("mocks/data/vehicles.json")
    fault_types_path: Path = Path("mocks/data/fault_types.json")

    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: SecretStr | None = None
    llm_model: str = "deepseek-v4.1-flash:cloud"
    llm_timeout_s: float = 60.0
    llm_pricing_path: Path = Path("config/pricing.yaml")
    ollama_api_key: SecretStr | None = None

    embed_base_url: str = "http://localhost:11434"
    embed_model: str = "bge-m3"

    searxng_url: str | None = None
    parts_search_enabled: bool = False

    database_path: Path = Path("var/mechanic.sqlite")
    auth_secret: SecretStr | None = None
    mechanic_login: str | None = None
    mechanic_password: SecretStr | None = None
    chief_login: str | None = None
    chief_password: SecretStr | None = None

    @field_validator("auth_secret")
    @classmethod
    def validate_auth_secret(cls, secret: SecretStr | None) -> SecretStr | None:
        if secret is None:
            return None
        try:
            size = len(secret.get_secret_value().encode("utf-8"))
        except UnicodeEncodeError:
            raise ValueError("AUTH_SECRET") from None
        if size < 32:
            raise ValueError("AUTH_SECRET")
        return secret

    @field_validator(
        "vehicles_path", "fault_types_path", "llm_pricing_path", "database_path"
    )
    @classmethod
    def resolve_data_path(cls, path: Path) -> Path:
        return path if path.is_absolute() else _REPO_ROOT / path
