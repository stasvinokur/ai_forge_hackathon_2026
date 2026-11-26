"""Точка сборки и запуска бэкенда."""

import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import AsyncExitStack, aclosing, asynccontextmanager

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from mechanic.application.agent import Agent, RefusalPolicy
from mechanic.application.ports import (
    DiagnosticsPort,
    LLMPort,
    MechanicStore,
    PartsSearchPort,
    PasswordHasher,
    VehicleRepo,
)
from mechanic.application.use_cases.auth import AuthService
from mechanic.application.use_cases.mechanic import MechanicService
from mechanic.domain.models import Role, User
from mechanic.domain.rules.applicability import ApplicabilityMatrix
from mechanic.domain.rules.ticket_policy import UrgencyRule
from mechanic.domain.rules.triage import TriageThresholds
from mechanic.infrastructure.auth.argon2 import Argon2Hasher
from mechanic.infrastructure.auth.jwt_cookie import JwtCookieIssuer
from mechanic.infrastructure.config_files import (
    DEFAULT_CONFIG_DIR,
    load_applicability,
    load_fault_terms,
    load_norms,
    load_triage,
    load_urgency,
)
from mechanic.infrastructure.data.vehicles import JsonVehicleRepo
from mechanic.infrastructure.http.ml import MlHttpClient
from mechanic.infrastructure.http.searxng import SearxngPartsSearch
from mechanic.infrastructure.http.toir import ToirHttpClient
from mechanic.infrastructure.llm.ollama import OllamaOpenAICompatLLM
from mechanic.infrastructure.manual_pages import IndexedManualPages
from mechanic.infrastructure.pdf_renderer import PdfPageRenderer
from mechanic.infrastructure.persistence.auth import SQLiteAuthStore
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.persistence.mechanic import SQLiteMechanicStore
from mechanic.infrastructure.rag.embeddings import OllamaEmbeddings
from mechanic.infrastructure.rag.hybrid import HybridSearch
from mechanic.infrastructure.settings import Settings
from mechanic.presentation.api.app import create_app
from mechanic.presentation.api.auth import router as auth_router
from mechanic.presentation.api.rate_limit import LoginRateLimiter
from mechanic.presentation.api.workshop import chief_router
from mechanic.presentation.api.workshop import router as workshop_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _agent_resources(
    settings: Settings, llm: LLMPort | None = None
) -> AsyncIterator[tuple[LLMPort, OllamaEmbeddings, PartsSearchPort | None]]:
    async with AsyncExitStack() as stack:
        if llm is None:
            llm = await stack.enter_async_context(
                aclosing(OllamaOpenAICompatLLM(settings))
            )
        client = await stack.enter_async_context(httpx.AsyncClient(timeout=10.0))
        yield (
            llm,
            OllamaEmbeddings(client, settings.embed_base_url, settings.embed_model),
            SearxngPartsSearch(client, settings.searxng_url)
            if settings.parts_search_enabled
            else None,
        )


def build_refusal_policy(settings: Settings) -> RefusalPolicy:
    if not settings.refusal_score_enabled:
        return RefusalPolicy()
    return RefusalPolicy(
        min_bm25_score=settings.refusal_min_bm25_score,
        min_cosine_similarity=settings.refusal_min_cosine_similarity,
    )


def _assemble_agent(
    vehicles: VehicleRepo,
    diagnostics: DiagnosticsPort,
    llm: LLMPort,
    embedder: OllamaEmbeddings,
    applicability: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    urgency_rules: Mapping[str, UrgencyRule],
    refusal_policy: RefusalPolicy,
    *,
    parts_search: PartsSearchPort | None = None,
    store: MechanicStore | None = None,
) -> Agent:
    index = DEFAULT_CONFIG_DIR.parent / "data" / "index"
    manuals = DEFAULT_CONFIG_DIR / "manuals.yaml"
    pages = IndexedManualPages(index / "chunks.jsonl", manuals)
    return Agent(
        vehicles=vehicles,
        diagnostics=diagnostics,
        knowledge=HybridSearch(index, manuals, embedder),
        pages=pages,
        llm=llm,
        manuals_by_engine=pages.manuals_by_engine,
        applicability=applicability,
        fault_terms=load_fault_terms(),
        thresholds=thresholds,
        urgency_rules=urgency_rules,
        norms=load_norms(),
        refusal_policy=refusal_policy,
        parts_search=parts_search,
        store=store,
    )


@asynccontextmanager
async def build_agent(
    settings: Settings, *, refusal_policy: RefusalPolicy | None = None
) -> AsyncIterator[Agent]:
    async with (
        httpx.AsyncClient(base_url=settings.mock_ml_url) as ml_client,
        _agent_resources(settings) as (llm, embedder, parts_search),
    ):
        yield _assemble_agent(
            JsonVehicleRepo(settings.vehicles_path),
            MlHttpClient(ml_client),
            llm,
            embedder,
            load_applicability(),
            load_triage(),
            load_urgency(),
            refusal_policy
            if refusal_policy is not None
            else build_refusal_policy(settings),
            parts_search=parts_search,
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


def build_app(
    settings: Settings | None = None,
    *,
    llm: LLMPort | None = None,
    ml_transport: httpx.AsyncBaseTransport | None = None,
    toir_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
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

        mechanic_store = SQLiteMechanicStore(database)
        mechanic_store.recover_stale_sending()
        app.state.page_renderer = PdfPageRenderer(
            DEFAULT_CONFIG_DIR.parent / "data" / "manuals"
        )
        vehicles = JsonVehicleRepo(config.vehicles_path)
        applicability = load_applicability()
        thresholds = load_triage()
        urgency_rules = load_urgency()
        async with (
            httpx.AsyncClient(
                base_url=config.mock_ml_url, transport=ml_transport
            ) as ml_client,
            httpx.AsyncClient(
                base_url=config.mock_toir_url, transport=toir_transport
            ) as toir_client,
            _agent_resources(config, llm) as (chat_model, embedder, parts_search),
        ):
            diagnostics = MlHttpClient(ml_client)
            app.state.mechanic = MechanicService(
                vehicles=vehicles,
                diagnostics=diagnostics,
                agent=_assemble_agent(
                    vehicles,
                    diagnostics,
                    chat_model,
                    embedder,
                    applicability,
                    thresholds,
                    urgency_rules,
                    build_refusal_policy(config),
                    parts_search=parts_search,
                    store=mechanic_store,
                ),
                toir=ToirHttpClient(toir_client),
                store=mechanic_store,
                applicability=applicability,
                thresholds=thresholds,
                urgency_rules=urgency_rules,
            )
            yield

    app = create_app(lifespan=lifespan)
    app.include_router(auth_router)
    app.include_router(workshop_router)
    app.include_router(chief_router)
    return app


app = build_app()
