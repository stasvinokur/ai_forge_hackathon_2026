"""Настройки бэкенда из окружения и корневого .env."""

from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from mechanic.application.vehicle_memory import (
    DEFAULT_MEMORY_EXCHANGES,
    DEFAULT_MEMORY_MAX_CHARS,
)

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
    task_materials_url: SecretStr | None = None

    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: SecretStr | None = None
    llm_model: str = "deepseek-v4.1-flash:cloud"
    llm_timeout_s: float = 60.0
    llm_reasoning_effort: Literal["none", "low", "medium", "high"] = "none"
    llm_pricing_path: Path = Path("config/pricing.yaml")
    ollama_api_key: SecretStr | None = None
    agent_memory_exchanges: int = Field(default=DEFAULT_MEMORY_EXCHANGES, ge=1, le=50)
    agent_memory_max_chars: int = Field(default=DEFAULT_MEMORY_MAX_CHARS, ge=800, le=20000)

    embed_base_url: str = "http://localhost:11434"
    embed_model: str = "bge-m3"
    index_dir: Path = Path("data/index")
    refusal_score_enabled: bool = True
    refusal_min_bm25_score: float = Field(default=3.5, ge=0, allow_inf_nan=False)
    refusal_min_cosine_similarity: float = Field(default=0.55, ge=-1, le=1)

    searxng_url: str | None = None
    parts_search_enabled: bool = False

    database_path: Path = Path("var/mechanic.sqlite")
    access_log_retention_days: int = Field(default=30, ge=1, le=365_000)
    auth_secret: SecretStr | None = None
    mechanic_login: str | None = None
    mechanic_password: SecretStr | None = None
    chief_login: str | None = None
    chief_password: SecretStr | None = None
    admin_login: str | None = None
    admin_password: SecretStr | None = None
    allowed_origins: str = ""
    daily_question_limit: int = Field(default=200, gt=0, le=2**63 - 1)
    mechanic_dev_mode: bool = False

    @property
    def api_origins(self) -> frozenset[str]:
        origins = {origin.strip() for origin in self.allowed_origins.split(",")}
        origins.discard("")
        if self.mechanic_dev_mode:
            origins.update(("http://localhost:5173", "http://127.0.0.1:5173"))
        return frozenset(origins)

    @field_validator("searxng_url")
    @classmethod
    def validate_searxng_url(cls, url: str | None) -> str | None:
        if url is None:
            return None
        if any(char.isspace() or ord(char) < 32 or char in "\\\x7f" for char in url):
            raise ValueError("SEARXNG_URL должен быть адресом HTTP(S).")
        try:
            parsed = urlsplit(url)
            if (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and parsed.port != 0
                and "@" not in parsed.netloc
                and not parsed.query
                and not parsed.fragment
            ):
                return url
        except ValueError:
            pass
        raise ValueError("SEARXNG_URL должен быть адресом HTTP(S).")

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
        "vehicles_path",
        "fault_types_path",
        "llm_pricing_path",
        "database_path",
        "index_dir",
    )
    @classmethod
    def resolve_data_path(cls, path: Path) -> Path:
        return path if path.is_absolute() else _REPO_ROOT / path


class EnvironmentSettings(Settings):
    """Настройки локальных команд из переменных окружения."""

    model_config = SettingsConfigDict(env_file=None)
