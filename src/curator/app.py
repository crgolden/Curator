from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final, TypedDict, cast

import httpx
from azure.identity import DefaultAzureCredential as SyncDefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential
from azure.servicebus.aio import ServiceBusClient
from azure.servicebus.management import ServiceBusAdministrationClient
from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import PlainTextResponse
from psycopg_pool import AsyncConnectionPool
from redis.asyncio import Redis

from curator.audit.repository import AccountActionLogRepository
from curator.catalog.ps_plus_repository import PsPlusRepository
from curator.catalog.ps_plus_walk_service import PsPlusWalkService
from curator.catalog.repository import CatalogRepository
from curator.catalog.store_backfill_service import StoreBackfillService
from curator.catalog_routes import router as catalog_router
from curator.collections.collection_orchestrator import CollectionOrchestrator
from curator.collections.repository import CollectionsRepository
from curator.collections_routes import router as collections_router
from curator.consoles_routes import router as consoles_router
from curator.devices_routes import router as devices_router
from curator.enrichment_keys_routes import router as enrichment_keys_router
from curator.enrichment_routes import router as enrichment_router
from curator.http_client import shared_ssl_context
from curator.identity_routes import router as identity_router
from curator.jobs import (
    ENRICHMENT_QUEUE,
    LIBRARY_REFRESH_CONTINUATION_QUEUE,
    LIBRARY_REFRESH_QUEUE,
    SCHEDULED_REFRESH_QUEUE,
)
from curator.jobs.ps_plus_walk_scheduler import PsPlusWalkScheduler
from curator.jobs.queue_depth_monitor import QueueDepthMonitor
from curator.jobs.queue_publisher import QueuePublisher
from curator.jobs.repository import JobRunsRepository
from curator.library.repository import LibraryRepository
from curator.library_routes import router as library_router
from curator.link_service import AgentFactory, PsnAgentLike
from curator.logger_name import CURATOR_LOGGER_NAME
from curator.me_routes import router as me_router
from curator.measured_sizes_routes import router as measured_sizes_router
from curator.persistence.connection import build_connection_pool
from curator.persistence.crypto import TokenCrypto
from curator.persistence.db_token_store import DbTokenStore
from curator.persistence.enrichment_keys_repository import EnrichmentKeysRepository
from curator.persistence.follow_repository import FollowRepository
from curator.persistence.profile_link_repository import ProfileLinkRepository
from curator.persistence.profile_repository import ProfileRepository
from curator.persistence.refresh_schedules_repository import RefreshSchedulesRepository
from curator.persistence.repository import Repository
from curator.preferences_routes import router as preferences_router
from curator.presence_routes import router as presence_router
from curator.profile_routes import router as profile_router
from curator.ps_plus_routes import router as ps_plus_router
from curator.psn.account_client import AccountClient, AccountClientFactory
from curator.psn.mutation_service import MutationService, MutationServiceFactory
from curator.psn.presence_client import PresenceClient, PresenceClientFactory
from curator.psn.rate_limiter import RedisRateLimiter
from curator.psn.repository import PinnedAccountRepository
from curator.psn.safety import MutationGuard
from curator.psn.session import PsnSession, RateLimiter
from curator.psn.social_client import SocialClient, SocialClientFactory
from curator.psn.store_client import StoreCatalogClient
from curator.psn.trophy_cache import CachedTrophyClient
from curator.psn.trophy_client import TrophyClient, TrophyClientFactory
from curator.psn_routes import router as psn_router
from curator.public_collections_routes import router as public_collections_router
from curator.redis_client import RedisAdapter, build_redis_client
from curator.refresh_schedules_routes import router as refresh_schedules_router
from curator.settings import Settings
from curator.social_routes import router as social_router
from curator.storage_devices_routes import router as storage_devices_router
from curator.telemetry import configure_telemetry, shutdown_telemetry
from curator.token_validation import JwtValidator, TokenValidatorLike
from curator.trophy_routes import router as trophy_router

if TYPE_CHECKING:
    from typing import Unpack

API_TITLE: Final = "Curator"
HEALTH_PATH: Final = "/health"
HEALTHY_BODY: Final = "Healthy"
INTERNAL_SERVER_ERROR_BODY: Final = "Internal Server Error"
UNHANDLED_EXCEPTION_MESSAGE: Final = "Unhandled exception on %s %s"
NO_PSN_LINK_MESSAGE: Final = "No PSN link for user {sub!r}."

STORE_TIMEOUT_SECONDS: Final = 45.0
HTTP_TIMEOUT_SECONDS: Final = 10.0
HTTP_CONNECT_TIMEOUT_SECONDS: Final = 5.0

COMPONENTS_KEY: Final = "components"
SECURITY_SCHEMES_KEY: Final = "securitySchemes"
PATHS_KEY: Final = "paths"
SECURITY_KEY: Final = "security"
BEARER_AUTH: Final = "BearerAuth"
BEARER_AUTH_SCHEMES: Final = {BEARER_AUTH: {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}}

logger = logging.getLogger(CURATOR_LOGGER_NAME)


class AppCollaborators(TypedDict, total=False):
    repository: Repository | None
    token_crypto: TokenCrypto | None
    agent_factory: AgentFactory | None
    token_validator: TokenValidatorLike | None
    pool: AsyncConnectionPool | None
    catalog_repository: CatalogRepository | None
    library_repository: LibraryRepository | None
    collections_repository: CollectionsRepository | None
    job_runs_repository: JobRunsRepository | None
    audit_repository: AccountActionLogRepository | None
    enrichment_keys_repository: EnrichmentKeysRepository | None
    profile_repository: ProfileRepository | None
    profile_link_repository: ProfileLinkRepository | None
    follow_repository: FollowRepository | None
    refresh_schedules_repository: RefreshSchedulesRepository | None
    ps_plus_repository: PsPlusRepository | None
    redis_client: Redis | None
    trophy_client_factory: TrophyClientFactory | None
    identity_client_factory: AccountClientFactory | None
    presence_client_factory: PresenceClientFactory | None
    social_client_factory: SocialClientFactory | None
    mutation_service_factory: MutationServiceFactory | None
    http_client: httpx.AsyncClient | None


@dataclass(frozen=True)
class _Given:
    repository: Repository | None = None
    token_crypto: TokenCrypto | None = None
    agent_factory: AgentFactory | None = None
    token_validator: TokenValidatorLike | None = None
    pool: AsyncConnectionPool | None = None
    catalog_repository: CatalogRepository | None = None
    library_repository: LibraryRepository | None = None
    collections_repository: CollectionsRepository | None = None
    job_runs_repository: JobRunsRepository | None = None
    audit_repository: AccountActionLogRepository | None = None
    enrichment_keys_repository: EnrichmentKeysRepository | None = None
    profile_repository: ProfileRepository | None = None
    profile_link_repository: ProfileLinkRepository | None = None
    follow_repository: FollowRepository | None = None
    refresh_schedules_repository: RefreshSchedulesRepository | None = None
    ps_plus_repository: PsPlusRepository | None = None
    redis_client: Redis | None = None
    trophy_client_factory: TrophyClientFactory | None = None
    identity_client_factory: AccountClientFactory | None = None
    presence_client_factory: PresenceClientFactory | None = None
    social_client_factory: SocialClientFactory | None = None
    mutation_service_factory: MutationServiceFactory | None = None
    http_client: httpx.AsyncClient | None = None


@dataclass(frozen=True)
class _ServiceBus:
    client: ServiceBusClient | None
    credential: DefaultAzureCredential | None
    admin_credential: SyncDefaultAzureCredential | None
    queue_depth_monitor: QueueDepthMonitor | None
    queue_publisher: QueuePublisher | None


@dataclass(frozen=True)
class _OwnedResources:
    pool: AsyncConnectionPool | None
    redis_client: Redis | None
    http_client: httpx.AsyncClient | None
    service_bus: _ServiceBus
    ps_plus_walk_scheduler: PsPlusWalkScheduler


def _given[T](value: T | None, build: Callable[[], T]) -> T:
    return value or build()


def _service_bus(settings: Settings, job_runs_repository: JobRunsRepository) -> _ServiceBus:
    client: ServiceBusClient | None
    credential: DefaultAzureCredential | None = None
    admin_credential: SyncDefaultAzureCredential | None = None
    queue_depth_monitor: QueueDepthMonitor | None = None
    if settings.service_bus_namespace:
        credential = DefaultAzureCredential()
        client = ServiceBusClient(
            fully_qualified_namespace=settings.service_bus_namespace,
            credential=credential,
        )
        admin_credential = SyncDefaultAzureCredential()
        queue_depth_monitor = QueueDepthMonitor(
            admin_client=ServiceBusAdministrationClient(
                fully_qualified_namespace=settings.service_bus_namespace,
                credential=admin_credential,
            ),
            queue_names=[LIBRARY_REFRESH_QUEUE, LIBRARY_REFRESH_CONTINUATION_QUEUE, ENRICHMENT_QUEUE],
        )
    elif settings.service_bus_connection_string:
        client = ServiceBusClient.from_connection_string(settings.service_bus_connection_string)
    else:
        client = None
    queue_publisher: QueuePublisher | None = None
    if client is not None:
        queue_publisher = QueuePublisher(
            library_refresh_sender=client.get_queue_sender(LIBRARY_REFRESH_QUEUE),
            enrichment_sender=client.get_queue_sender(ENRICHMENT_QUEUE),
            scheduled_refresh_sender=client.get_queue_sender(SCHEDULED_REFRESH_QUEUE),
            job_runs_repository=job_runs_repository,
        )
    return _ServiceBus(
        client=client,
        credential=credential,
        admin_credential=admin_credential,
        queue_depth_monitor=queue_depth_monitor,
        queue_publisher=queue_publisher,
    )


def _lifespan(owned: _OwnedResources) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        await _start_owned_resources(owned)
        try:
            yield
        finally:
            await _stop_owned_resources(owned)

    return lifespan


async def _start_owned_resources(owned: _OwnedResources) -> None:
    if owned.pool is not None:
        await owned.pool.open(wait=True)
    if owned.redis_client is not None:
        await owned.redis_client.ping()
    if owned.service_bus.queue_depth_monitor is not None:
        owned.service_bus.queue_depth_monitor.start()
    owned.ps_plus_walk_scheduler.start()


async def _stop_owned_resources(owned: _OwnedResources) -> None:
    service_bus = owned.service_bus
    await owned.ps_plus_walk_scheduler.stop()
    if service_bus.queue_depth_monitor is not None:
        await service_bus.queue_depth_monitor.stop()
    if service_bus.client is not None:
        await service_bus.client.close()
    if service_bus.credential is not None:
        await service_bus.credential.close()
    if service_bus.admin_credential is not None:
        service_bus.admin_credential.close()
    if owned.http_client is not None:
        await owned.http_client.aclose()
    if owned.redis_client is not None:
        await owned.redis_client.aclose()
    if owned.pool is not None:
        await owned.pool.close()
    shutdown_telemetry()


def create_app(settings: Settings | None = None, **collaborators: Unpack[AppCollaborators]) -> FastAPI:
    settings = settings or Settings.from_config()
    given = _Given(**collaborators)
    owns_pool = given.repository is None and given.pool is None
    pool = given.pool or (build_connection_pool(settings.database_url) if given.repository is None else None)
    shared_pool = cast(AsyncConnectionPool, pool)

    owns_redis = given.redis_client is None
    redis_client = given.redis_client or build_redis_client(settings)
    redis_adapter = RedisAdapter(redis_client) if redis_client is not None else None
    rate_limiter: RateLimiter | None = RedisRateLimiter(redis_adapter) if redis_adapter is not None else None

    repository = _given(given.repository, lambda: Repository(shared_pool))
    token_crypto = _given(given.token_crypto, lambda: TokenCrypto.from_config(settings.token_key))
    agent_factory = _given(
        given.agent_factory,
        lambda: _default_agent_factory(repository, token_crypto, rate_limiter, redis_adapter),
    )
    trophy_client_factory = _given(
        given.trophy_client_factory,
        lambda: _default_trophy_client_factory(repository, token_crypto, rate_limiter, redis_adapter),
    )
    identity_client_factory = _given(
        given.identity_client_factory,
        lambda: _default_identity_client_factory(repository, token_crypto, rate_limiter, redis_adapter),
    )
    presence_client_factory = _given(
        given.presence_client_factory,
        lambda: _default_presence_client_factory(repository, token_crypto, rate_limiter, redis_adapter),
    )
    social_client_factory = _given(
        given.social_client_factory,
        lambda: _default_social_client_factory(repository, token_crypto, rate_limiter, redis_adapter),
    )
    token_validator = _given(given.token_validator, lambda: JwtValidator(settings.oidc_authority))
    catalog_repository = _given(given.catalog_repository, lambda: CatalogRepository(shared_pool))
    library_repository = _given(given.library_repository, lambda: LibraryRepository(shared_pool))
    collections_repository = _given(given.collections_repository, lambda: CollectionsRepository(shared_pool))
    collection_orchestrator = CollectionOrchestrator(collections_repository)
    store_catalog_client = StoreCatalogClient(
        httpx.AsyncClient(timeout=STORE_TIMEOUT_SECONDS, verify=shared_ssl_context()),
        endpoint=settings.store_graphql_endpoint,
        query_hashes=settings.store_query_hashes,
    )
    store_backfill_service = StoreBackfillService(store_catalog_client, catalog_repository)
    ps_plus_repository = _given(given.ps_plus_repository, lambda: PsPlusRepository(shared_pool))
    ps_plus_walk_service = PsPlusWalkService(store_catalog_client, ps_plus_repository, catalog_repository)
    ps_plus_walk_scheduler = PsPlusWalkScheduler(ps_plus_walk_service, ps_plus_repository)
    job_runs_repository = _given(given.job_runs_repository, lambda: JobRunsRepository(shared_pool))
    audit_repository = _given(given.audit_repository, lambda: AccountActionLogRepository(shared_pool))
    enrichment_keys_repository = _given(given.enrichment_keys_repository, lambda: EnrichmentKeysRepository(shared_pool))
    profile_repository = _given(given.profile_repository, lambda: ProfileRepository(shared_pool))
    profile_link_repository = _given(given.profile_link_repository, lambda: ProfileLinkRepository(shared_pool))
    follow_repository = _given(given.follow_repository, lambda: FollowRepository(shared_pool))
    refresh_schedules_repository = _given(
        given.refresh_schedules_repository, lambda: RefreshSchedulesRepository(shared_pool)
    )
    mutation_service_factory = _given(
        given.mutation_service_factory,
        lambda: _default_mutation_service_factory(
            repository, token_crypto, rate_limiter, redis_adapter, shared_pool, audit_repository
        ),
    )

    http_client = _given(
        given.http_client,
        lambda: httpx.AsyncClient(
            timeout=httpx.Timeout(HTTP_TIMEOUT_SECONDS, connect=HTTP_CONNECT_TIMEOUT_SECONDS),
            verify=shared_ssl_context(),
        ),
    )

    service_bus = _service_bus(settings, job_runs_repository)
    owned = _OwnedResources(
        pool=pool if owns_pool else None,
        redis_client=redis_client if owns_redis else None,
        http_client=http_client if given.http_client is None else None,
        service_bus=service_bus,
        ps_plus_walk_scheduler=ps_plus_walk_scheduler,
    )

    app = _CuratorApi(title=API_TITLE, lifespan=_lifespan(owned))

    app.state.settings = settings
    app.state.http_client = http_client
    app.state.repository = repository
    app.state.token_crypto = token_crypto
    app.state.agent_factory = agent_factory
    app.state.trophy_client_factory = trophy_client_factory
    app.state.identity_client_factory = identity_client_factory
    app.state.presence_client_factory = presence_client_factory
    app.state.social_client_factory = social_client_factory
    app.state.redis_client = redis_client
    app.state.redis_adapter = redis_adapter
    app.state.token_validator = token_validator
    app.state.catalog_repository = catalog_repository
    app.state.store_backfill_service = store_backfill_service
    app.state.store_catalog_client = store_catalog_client
    app.state.ps_plus_repository = ps_plus_repository
    app.state.ps_plus_walk_service = ps_plus_walk_service
    app.state.ps_plus_walk_scheduler = ps_plus_walk_scheduler
    app.state.library_repository = library_repository
    app.state.collections_repository = collections_repository
    app.state.collection_orchestrator = collection_orchestrator
    app.state.job_runs_repository = job_runs_repository
    app.state.audit_repository = audit_repository
    app.state.enrichment_keys_repository = enrichment_keys_repository
    app.state.profile_repository = profile_repository
    app.state.profile_link_repository = profile_link_repository
    app.state.follow_repository = follow_repository
    app.state.refresh_schedules_repository = refresh_schedules_repository
    app.state.mutation_service_factory = mutation_service_factory
    app.state.queue_publisher = service_bus.queue_publisher
    app.state.queue_depth_monitor = service_bus.queue_depth_monitor

    app.include_router(me_router)
    app.include_router(psn_router)
    app.include_router(catalog_router)
    app.include_router(enrichment_router)
    app.include_router(library_router)
    app.include_router(collections_router)
    app.include_router(consoles_router)
    app.include_router(storage_devices_router)
    app.include_router(measured_sizes_router)
    app.include_router(trophy_router)
    app.include_router(preferences_router)
    app.include_router(identity_router)
    app.include_router(presence_router)
    app.include_router(devices_router)
    app.include_router(enrichment_keys_router)
    app.include_router(profile_router)
    app.include_router(refresh_schedules_router)
    app.include_router(ps_plus_router)
    app.include_router(social_router)
    app.include_router(public_collections_router)

    @app.get(HEALTH_PATH)
    async def health() -> PlainTextResponse:
        """Fleet-convention health probe: plain-text ``"Healthy"``, no auth required."""
        return PlainTextResponse(HEALTHY_BODY)

    @app.exception_handler(Exception)
    async def _log_unhandled_exception(request: Request, exc: Exception) -> PlainTextResponse:
        logger.error(UNHANDLED_EXCEPTION_MESSAGE, request.method, request.url.path, exc_info=exc)
        return PlainTextResponse(INTERNAL_SERVER_ERROR_BODY, status_code=HTTPStatus.INTERNAL_SERVER_ERROR)

    configure_telemetry(app, settings)

    return app


def _openapi_schema_with_bearer_auth(app: FastAPI) -> dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema

    schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
    schema.setdefault(COMPONENTS_KEY, {})[SECURITY_SCHEMES_KEY] = BEARER_AUTH_SCHEMES
    for path, path_item in schema.get(PATHS_KEY, {}).items():
        if path == HEALTH_PATH:
            continue
        for operation in path_item.values():
            operation[SECURITY_KEY] = [{BEARER_AUTH: []}]

    app.openapi_schema = schema
    return schema


class _CuratorApi(FastAPI):
    def openapi(self) -> dict[str, Any]:
        return _openapi_schema_with_bearer_auth(self)


def _default_agent_factory(
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
) -> AgentFactory:
    async def factory(sub: str, npsso: str | None = None) -> PsnAgentLike:
        token_store = DbTokenStore(sub, repository, token_crypto, redis_adapter)
        session = await PsnSession.restore(npsso, token_store, rate_limiter=rate_limiter)
        return AccountClient(session)

    return factory


async def _linked_session(
    sub: str,
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
) -> PsnSession:
    token_store = DbTokenStore(sub, repository, token_crypto, redis_adapter)
    if await token_store.load() is None:
        raise RuntimeError(NO_PSN_LINK_MESSAGE.format(sub=sub))
    return await PsnSession.restore(None, token_store, rate_limiter=rate_limiter)


def _default_trophy_client_factory(
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
) -> TrophyClientFactory:
    async def factory(sub: str) -> TrophyClient | CachedTrophyClient:
        session = await _linked_session(sub, repository, token_crypto, rate_limiter, redis_adapter)
        client = TrophyClient(session)
        if redis_adapter is None:
            return client
        return CachedTrophyClient(client, redis_adapter)

    return factory


def _default_identity_client_factory(
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
) -> AccountClientFactory:
    async def factory(sub: str) -> AccountClient:
        session = await _linked_session(sub, repository, token_crypto, rate_limiter, redis_adapter)
        return AccountClient(session)

    return factory


def _default_presence_client_factory(
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
) -> PresenceClientFactory:
    async def factory(sub: str) -> PresenceClient:
        session = await _linked_session(sub, repository, token_crypto, rate_limiter, redis_adapter)
        return PresenceClient(session)

    return factory


def _default_mutation_service_factory(
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
    pool: AsyncConnectionPool,
    audit_repository: AccountActionLogRepository,
) -> MutationServiceFactory:
    async def factory(sub: str) -> MutationService:
        session = await _linked_session(sub, repository, token_crypto, rate_limiter, redis_adapter)
        guard = MutationGuard(sub, PinnedAccountRepository(pool), repository, audit_repository)
        return MutationService(session, guard)

    return factory


def _default_social_client_factory(
    repository: Repository,
    token_crypto: TokenCrypto,
    rate_limiter: RateLimiter | None,
    redis_adapter: RedisAdapter | None,
) -> SocialClientFactory:
    async def factory(sub: str) -> SocialClient:
        session = await _linked_session(sub, repository, token_crypto, rate_limiter, redis_adapter)
        return SocialClient(session)

    return factory
