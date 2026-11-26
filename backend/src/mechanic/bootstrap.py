"""Точка сборки и запуска бэкенда."""

import logging
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from mechanic.application.agent import Agent, RefusalPolicy
from mechanic.application.ports import PasswordHasher
from mechanic.application.use_cases.auth import AuthService
from mechanic.domain.models import Role, User
from mechanic.infrastructure.auth.argon2 import Argon2Hasher
from mechanic.infrastructure.auth.jwt_cookie import JwtCookieIssuer
from mechanic.infrastructure.config_files import (
    DEFAULT_CONFIG_DIR,
    load_applicability,
    load_fault_terms,
    load_triage,
    load_urgency,
)
from mechanic.infrastructure.data.vehicles import JsonVehicleRepo
from mechanic.infrastructure.http.ml import MlHttpClient
from mechanic.infrastructure.llm.ollama import OllamaOpenAICompatLLM
from mechanic.infrastructure.manual_pages import IndexedManualPages
from mechanic.infrastructure.persistence.auth import SQLiteAuthStore
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.rag.embeddings import OllamaEmbeddings
from mechanic.infrastructure.rag.hybrid import HybridSearch
from mechanic.infrastructure.settings import Settings
from mechanic.presentation.api.app import create_app
from mechanic.presentation.api.auth import router as auth_router
from mechanic.presentation.api.rate_limit import LoginRateLimiter

logger = logging.getLogger(__name__)


@asynccontextmanager
async def build_agent(
    settings: Settings, *, refusal_policy: RefusalPolicy | None = None
) -> AsyncIterator[Agent]:
    index = DEFAULT_CONFIG_DIR.parent / "data" / "index"
    manuals = DEFAULT_CONFIG_DIR / "manuals.yaml"
    pages = IndexedManualPages(index / "chunks.jsonl", manuals)
    async with (
        aclosing(OllamaOpenAICompatLLM(settings)) as llm,
        httpx.AsyncClient(base_url=settings.mock_ml_url) as ml_client,
        httpx.AsyncClient(timeout=10.0) as embedding_client,
    ):
        embedder = OllamaEmbeddings(
            embedding_client, settings.embed_base_url, settings.embed_model
        )
        yield Agent(
            vehicles=JsonVehicleRepo(settings.vehicles_path),
            diagnostics=MlHttpClient(ml_client),
            knowledge=HybridSearch(index, manuals, embedder),
            pages=pages,
            llm=llm,
            manuals_by_engine=pages.manuals_by_engine,
            applicability=load_applicability(),
            fault_terms=load_fault_terms(),
            thresholds=load_triage(),
            urgency_rules=load_urgency(),
            refusal_policy=refusal_policy,
        )


def _seed_users(
    settings: Settings, store: SQLiteAuthStore, hasher: PasswordHasher
) -> None:
    users: list[tuple[User, SecretStr]] = []
    for role, login, password in (
        (Role.MECHANIC, settings.mechanic_login, settings.mechanic_password),
        (Role.CHIEF, settings.chief_login, settings.chief_password),
    ):
        if not password:
            logger.warning(
                "Учётная запись роли %s пропущена, поскольку пароль не задан.", role
            )
        elif not login or not login.strip():
            logger.warning(
                "Учётная запись роли %s пропущена, поскольку логин не задан.", role
            )
        else:
            users.append((User(login=login, role=role), password))
    store.seed_users(users, hasher)


def build_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        config = settings if settings is not None else Settings()
        database = Database(config.database_path)
        database.initialize()
        store = SQLiteAuthStore(database)
        hasher = Argon2Hasher()
        _seed_users(config, store, hasher)

        tokens = JwtCookieIssuer(config.auth_secret) if config.auth_secret else None
        if tokens is None:
            logger.warning("Вход в систему недоступен, поскольку AUTH_SECRET не задан.")
        app.state.auth = AuthService(store, hasher, tokens, store)
        app.state.login_rate_limiter = LoginRateLimiter()
        yield

    app = create_app(lifespan=lifespan)
    app.include_router(auth_router)
    return app


app = build_app()
