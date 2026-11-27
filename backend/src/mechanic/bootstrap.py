"""Точка сборки и запуска бэкенда."""

import logging
from asyncio import Lock
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from sqlite3 import Error as SQLiteError
from urllib.parse import quote
from weakref import WeakValueDictionary

import httpx
import yaml
from fastapi import Depends, FastAPI
from pydantic import SecretStr

from mechanic.application.agent import Agent, RefusalPolicy
from mechanic.application.knowledge import KnowledgeSearchPort
from mechanic.application.ports import (
    DiagnosticsPort,
    LLMPort,
    MechanicStore,
    PartsSearchPort,
    PasswordHasher,
    VehicleRepo,
)
from mechanic.application.use_cases.auth import AuthService
from mechanic.application.use_cases.costs import CostsService
from mechanic.application.use_cases.delay_costs import DelayCostService
from mechanic.application.use_cases.market_offers import MarketOffersService
from mechanic.application.use_cases.mechanic import MechanicService
from mechanic.application.use_cases.question_quota import DailyQuestionQuota
from mechanic.application.vehicle_memory import (
    DEFAULT_MEMORY_EXCHANGES,
    DEFAULT_MEMORY_MAX_CHARS,
)
from mechanic.domain.models import Role, User
from mechanic.domain.parts import PartsKits
from mechanic.domain.rules.applicability import ApplicabilityMatrix
from mechanic.domain.rules.privacy import JournalRedactor
from mechanic.domain.rules.ticket_policy import UrgencyPolicy
from mechanic.domain.rules.triage import TriageThresholds
from mechanic.infrastructure.auth.argon2 import Argon2Hasher
from mechanic.infrastructure.auth.jwt_cookie import JwtCookieIssuer
from mechanic.infrastructure.config_files import (
    DEFAULT_CONFIG_DIR,
    load_applicability,
    load_delay_cost,
    load_fault_terms,
    load_manufacturer_contacts,
    load_norms,
    load_parts_kits,
    load_procedure_actions,
    load_triage,
    load_urgency,
)
from mechanic.infrastructure.data.price_index import EisPriceIndex
from mechanic.infrastructure.data.vehicles import JsonVehicleRepo
from mechanic.infrastructure.http.ml import MlHttpClient
from mechanic.infrastructure.http.searxng import SearxngPartsSearch
from mechanic.infrastructure.http.toir import ToirHttpClient
from mechanic.infrastructure.llm.ollama import OllamaOpenAICompatLLM
from mechanic.infrastructure.manual_pages import IndexedManualPages
from mechanic.infrastructure.pdf_renderer import PdfPageRenderer
from mechanic.infrastructure.persistence.access import SQLiteAccessLog
from mechanic.infrastructure.persistence.admin import SQLiteAdminJournal
from mechanic.infrastructure.persistence.auth import SQLiteAuthStore
from mechanic.infrastructure.persistence.database import Database
from mechanic.infrastructure.persistence.mechanic import SQLiteMechanicStore
from mechanic.infrastructure.persistence.prices import SQLiteFleetPriceStore
from mechanic.infrastructure.persistence.question_quota import SQLiteQuestionQuota
from mechanic.infrastructure.rag.embeddings import EmbeddingIndexError, OllamaEmbeddings
from mechanic.infrastructure.rag.hybrid import HybridSearch
from mechanic.infrastructure.readiness import DependencyReadiness
from mechanic.infrastructure.settings import Settings
from mechanic.presentation.api.access import router as access_router
from mechanic.presentation.api.access_log import AccessLogMiddleware
from mechanic.presentation.api.admin import router as admin_router
from mechanic.presentation.api.app import create_app
from mechanic.presentation.api.auth import SESSION_COOKIE
from mechanic.presentation.api.auth import router as auth_router
from mechanic.presentation.api.costs import router as costs_router
from mechanic.presentation.api.market_offers import router as market_offers_router
from mechanic.presentation.api.rate_limit import LoginRateLimiter
from mechanic.presentation.api.readiness import require_workshop_ready
from mechanic.presentation.api.readiness import router as readiness_router
from mechanic.presentation.api.workshop import chief_router
from mechanic.presentation.api.workshop import router as workshop_router

logger = logging.getLogger(__name__)
_PRICES_DIR = DEFAULT_CONFIG_DIR.parent / "data" / "prices"
_MANUALS_CONFIG = DEFAULT_CONFIG_DIR / "manuals.yaml"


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


def _load_knowledge(
    settings: Settings, embedder: OllamaEmbeddings,
) -> tuple[HybridSearch, IndexedManualPages]:
    return (
        HybridSearch(settings.index_dir, _MANUALS_CONFIG, embedder),
        IndexedManualPages(settings.index_dir / "chunks.jsonl", _MANUALS_CONFIG),
    )


def _assemble_agent(
    vehicles: VehicleRepo,
    diagnostics: DiagnosticsPort,
    llm: LLMPort,
    knowledge: KnowledgeSearchPort,
    pages: IndexedManualPages,
    applicability: ApplicabilityMatrix,
    thresholds: TriageThresholds,
    urgency_rules: UrgencyPolicy,
    refusal_policy: RefusalPolicy,
    parts_kits: PartsKits,
    *,
    parts_search: PartsSearchPort | None = None,
    store: MechanicStore | None = None,
    memory_exchanges: int = DEFAULT_MEMORY_EXCHANGES,
    memory_max_chars: int = DEFAULT_MEMORY_MAX_CHARS,
    journal_redactor: JournalRedactor | None = None,
) -> Agent:
    return Agent(
        vehicles=vehicles,
        diagnostics=diagnostics,
        knowledge=knowledge,
        pages=pages,
        llm=llm,
        manuals_by_engine=pages.manuals_by_engine,
        applicability=applicability,
        fault_terms=load_fault_terms(),
        procedure_actions=load_procedure_actions(),
        thresholds=thresholds,
        urgency_rules=urgency_rules,
        norms=load_norms(),
        manufacturer_contacts=load_manufacturer_contacts(),
        parts_kits=parts_kits,
        refusal_policy=refusal_policy,
        parts_search=parts_search,
        store=store,
        memory_exchanges=memory_exchanges,
        memory_max_chars=memory_max_chars,
        journal_redactor=journal_redactor,
    )


def _journal_redactor(settings: Settings) -> JournalRedactor:
    credentials = (
        secret.get_secret_value()
        for secret in (
            settings.llm_api_key,
            settings.ollama_api_key,
            settings.auth_secret,
            settings.mechanic_password,
            settings.chief_password,
            settings.admin_password,
        )
        if secret is not None
    )
    return JournalRedactor(
        variant
        for credential in credentials
        for variant in (credential, quote(credential, safe=""))
    )


@asynccontextmanager
async def build_agent(
    settings: Settings, *, refusal_policy: RefusalPolicy | None = None
) -> AsyncIterator[Agent]:
    async with (
        httpx.AsyncClient(base_url=settings.mock_ml_url) as ml_client,
        _agent_resources(settings) as (llm, embedder, parts_search),
    ):
        knowledge, pages = _load_knowledge(settings, embedder)
        yield _assemble_agent(
            JsonVehicleRepo(settings.vehicles_path),
            MlHttpClient(ml_client),
            llm,
            knowledge,
            pages,
            load_applicability(),
            load_triage(),
            load_urgency(),
            refusal_policy
            if refusal_policy is not None
            else build_refusal_policy(settings),
            load_parts_kits(),
            parts_search=parts_search,
            journal_redactor=_journal_redactor(settings),
        )


def _seed_users(
    settings: Settings, store: SQLiteAuthStore, hasher: PasswordHasher
) -> None:
    users: list[tuple[User, SecretStr]] = []
    for role, login, password in (
        (Role.MECHANIC, settings.mechanic_login, settings.mechanic_password),
        (Role.CHIEF, settings.chief_login, settings.chief_password),
        (Role.ADMIN, settings.admin_login, settings.admin_password),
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
    readiness_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        config = settings if settings is not None else Settings()
        app.state.allowed_origins = config.api_origins
        app.state.workshop_ready = False
        app.state.admin_journal = None
        app.state.access_log = None
        database = Database(config.database_path)
        store = SQLiteAuthStore(database)
        redactor = _journal_redactor(config)
        mechanic_store = SQLiteMechanicStore(database, redactor)
        hasher = Argon2Hasher()
        try:
            database.initialize()
            _seed_users(config, store, hasher)
            mechanic_store.recover_stale_sending()
        except (OSError, SQLiteError, RuntimeError) as error:
            logger.error("Не удалось подготовить SQLite (%s).", type(error).__name__)
            database_ready = False
        else:
            database_ready = True

        tokens = (
            JwtCookieIssuer(config.auth_secret)
            if database_ready and config.auth_secret
            else None
        )
        if config.auth_secret is None:
            logger.warning("Вход в систему недоступен, поскольку AUTH_SECRET не задан.")
        app.state.auth = AuthService(store, hasher, tokens, store)
        app.state.login_rate_limiter = LoginRateLimiter()
        vehicles = None
        if database_ready:
            access_log = SQLiteAccessLog(database, config.access_log_retention_days)
            app.state.access_log = access_log
            try:
                access_log.purge_expired()
            except (OSError, SQLiteError) as error:
                logger.error("Не удалось очистить журнал посещений (%s).", type(error).__name__)
            try:
                vehicles = JsonVehicleRepo(config.vehicles_path)
            except (OSError, ValueError, KeyError, TypeError) as error:
                logger.error(
                    "Не удалось загрузить карточки машин (%s).", type(error).__name__
                )
            app.state.admin_journal = SQLiteAdminJournal(database, redactor, vehicles)

        async with (
            httpx.AsyncClient(
                base_url=config.mock_ml_url, transport=ml_transport
            ) as ml_client,
            httpx.AsyncClient(
                base_url=config.mock_toir_url, transport=toir_transport
            ) as toir_client,
            httpx.AsyncClient(
                timeout=1.0, transport=readiness_transport
            ) as readiness_client,
            _agent_resources(config, llm) as (chat_model, embedder, parts_search),
        ):
            index_error = None
            try:
                knowledge, pages = _load_knowledge(config, embedder)
            except (
                OSError,
                ValueError,
                LookupError,
                TypeError,
                EmbeddingIndexError,
                yaml.YAMLError,
            ) as error:
                if isinstance(error, FileNotFoundError) and error.filename == str(
                    config.index_dir / "chunks.jsonl"
                ):
                    index_error = "Индекс руководств не найден: make manuals && make index"
                else:
                    index_error = f"Не удалось загрузить индекс знаний ({type(error).__name__})."
                logger.error("%s", index_error)
                knowledge = pages = None

            benchmarks = EisPriceIndex(_PRICES_DIR)
            app.state.readiness = DependencyReadiness(
                database if database_ready else None,
                lambda: knowledge.chunk_count if knowledge is not None else 0,
                ml_client,
                toir_client,
                readiness_client,
                config,
                prices_available=benchmarks.available,
                index_error=index_error,
            )
            if not database_ready or knowledge is None or pages is None or vehicles is None:
                yield
                return

            app.state.question_quota = DailyQuestionQuota(
                SQLiteQuestionQuota(database), config.daily_question_limit
            )
            app.state.page_renderer = PdfPageRenderer(
                DEFAULT_CONFIG_DIR.parent / "data" / "manuals"
            )
            parts_kits = load_parts_kits()
            delay_costs = DelayCostService(load_delay_cost(), benchmarks)
            costs = CostsService(
                vehicles,
                mechanic_store,
                SQLiteFleetPriceStore(database),
                benchmarks,
                parts_kits,
                delay_costs,
            )
            app.state.costs = costs
            applicability = load_applicability()
            thresholds = load_triage()
            urgency_rules = load_urgency()
            diagnostics = MlHttpClient(ml_client)
            app.state.market_offers = MarketOffersService(
                vehicles, mechanic_store, parts_kits, costs, parts_search
            )
            app.state.market_offer_locks = WeakValueDictionary[str, Lock]()
            app.state.mechanic = MechanicService(
                vehicles=vehicles,
                diagnostics=diagnostics,
                agent=_assemble_agent(
                    vehicles,
                    diagnostics,
                    chat_model,
                    knowledge,
                    pages,
                    applicability,
                    thresholds,
                    urgency_rules,
                    build_refusal_policy(config),
                    parts_kits,
                    parts_search=parts_search,
                    store=mechanic_store,
                    memory_exchanges=config.agent_memory_exchanges,
                    memory_max_chars=config.agent_memory_max_chars,
                    journal_redactor=redactor,
                ),
                toir=ToirHttpClient(toir_client),
                store=mechanic_store,
                applicability=applicability,
                thresholds=thresholds,
                urgency_rules=urgency_rules,
                parts_kits=parts_kits,
                delay_costs=delay_costs,
                journal_redactor=redactor,
            )
            app.state.workshop_ready = True
            yield

    app = create_app(lifespan=lifespan)
    app.add_middleware(AccessLogMiddleware, session_cookie=SESSION_COOKIE)
    app.include_router(auth_router)
    app.include_router(access_router)
    app.include_router(readiness_router)
    for router in (workshop_router, chief_router, costs_router, market_offers_router):
        app.include_router(router, dependencies=[Depends(require_workshop_ready)])
    app.include_router(admin_router)
    return app


app = build_app()
