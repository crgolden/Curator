from __future__ import annotations

import random
from http import HTTPStatus

from fastapi.testclient import TestClient

from curator import collections_routes, enrichment_keys_routes, psn_routes
from curator.app import create_app
from curator.collections.collection_orchestrator import CollectionResult
from curator.collections.game_candidate import GameCandidate
from curator.collections.repository import (
    GET_STORAGE_DEVICE_SQL,
    SET_STORAGE_DEVICE_ATTACHMENT_SQL,
    CollectionsRepository,
    StorageDeviceKind,
)
from curator.enrichment_keys_routes import Provider
from curator.persistence.crypto import TokenCrypto
from curator.testing.generated import (
    lowercase_token,
    new_console_id,
    new_definition_id,
    new_game_id,
    new_game_title,
    new_genre_name,
    new_identity_sub,
    new_opaque_token,
    new_review_score,
    new_size_gb,
    new_small_count,
    new_storage_device_id,
)
from test_collections_repository import FakePool
from test_collections_routes import FakeCatalogRepository, FakeOrchestrator, _definition
from test_collections_routes import FakeCollectionsRepository as _RunCollectionsRepository
from test_enrichment_keys_routes import FakeEnrichmentKeysRepository
from test_routes import (
    NEW_IAT,
    OLD_IAT,
    FakeAgentFactory,
    FakeAuditRepository,
    FakeLibraryRepository,
    FakeRefreshSchedulesRepository,
    FakeRepository,
    FakeTokenValidator,
    _bearer,
    _claims,
    _make_settings,
    _path,
    _seed_link,
)


class _InstallTrackingCollectionsRepository(_RunCollectionsRepository):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.set_console_install_calls: list[tuple[str, str, bool]] = []
        self.set_storage_device_install_calls: list[tuple[str, str, bool]] = []

    async def set_console_install(self, console_id, game_id, installed):
        self.set_console_install_calls.append((console_id, game_id, installed))

    async def set_storage_device_install(self, device_id, game_id, installed):
        self.set_storage_device_install_calls.append((device_id, game_id, installed))


def test_a_collection_run_never_writes_console_or_storage_device_install_state():
    definition = _definition(definition_id=new_definition_id(), identity_sub=new_identity_sub())
    candidate = GameCandidate(
        game_id=new_game_id(),
        title=new_game_title(),
        genre=new_genre_name(),
        aaa_tier=lowercase_token(),
        franchise=lowercase_token(),
        composite_score=new_review_score(),
        rank_score=new_small_count(),
        size_gb=new_size_gb(),
    )
    orchestrator = FakeOrchestrator(
        result=CollectionResult(included=(candidate,), excluded=(), used_gb=candidate.size_gb)
    )
    collections_repository = _InstallTrackingCollectionsRepository(definitions=[definition])

    repository = FakeRepository()
    token_crypto = TokenCrypto(TokenCrypto.generate_key())
    validator = FakeTokenValidator()
    app = create_app(
        _make_settings(),
        repository=repository,
        token_crypto=token_crypto,
        agent_factory=FakeAgentFactory(repository, token_crypto),
        token_validator=validator,
        catalog_repository=FakeCatalogRepository(),
    )
    app.state.collection_orchestrator = orchestrator
    app.state.collections_repository = collections_repository
    client = TestClient(app)
    token = new_opaque_token()
    validator.register(token, _claims(sub=definition.identity_sub))

    response = client.post(
        _path(client, collections_routes.run_definition, definition_id=definition.definition_id),
        headers=_bearer(token),
    )

    assert response.status_code == HTTPStatus.CREATED
    assert collections_repository.set_console_install_calls == []
    assert collections_repository.set_storage_device_install_calls == []


async def test_the_install_tracking_fake_records_calls_unlike_a_collection_run():
    collections_repository = _InstallTrackingCollectionsRepository(definitions=[])
    console_id, device_id, game_id = new_console_id(), new_storage_device_id(), new_game_id()

    await collections_repository.set_console_install(console_id, game_id, True)
    await collections_repository.set_storage_device_install(device_id, game_id, True)

    assert collections_repository.set_console_install_calls == [(console_id, game_id, True)]
    assert collections_repository.set_storage_device_install_calls == [(device_id, game_id, True)]


def test_deleting_an_enrichment_key_does_not_reverify_the_psn_link():
    sub = new_identity_sub()
    repo = FakeRepository()
    crypto = TokenCrypto(TokenCrypto.generate_key())
    agent_factory = FakeAgentFactory(repo, crypto)
    _seed_link(repo, crypto, sub, last_verified_at=OLD_IAT)
    validator = FakeTokenValidator()
    token = new_opaque_token()
    validator.register(token, _claims(sub=sub, iat=NEW_IAT))
    app = create_app(
        _make_settings(),
        repository=repo,
        token_crypto=crypto,
        agent_factory=agent_factory,
        token_validator=validator,
        enrichment_keys_repository=FakeEnrichmentKeysRepository(),
        audit_repository=FakeAuditRepository(),
    )
    client = TestClient(app)

    response = client.delete(
        _path(client, enrichment_keys_routes.delete_enrichment_key, provider=random.choice(list(Provider))),
        headers=_bearer(token),
    )

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert agent_factory.calls == []


def test_unlinking_psn_does_reverify_the_link_unlike_deleting_a_key():
    sub = new_identity_sub()
    repo = FakeRepository()
    crypto = TokenCrypto(TokenCrypto.generate_key())
    agent_factory = FakeAgentFactory(repo, crypto)
    _seed_link(repo, crypto, sub, last_verified_at=OLD_IAT)
    validator = FakeTokenValidator()
    token = new_opaque_token()
    validator.register(token, _claims(sub=sub, iat=NEW_IAT))
    app = create_app(
        _make_settings(),
        repository=repo,
        token_crypto=crypto,
        agent_factory=agent_factory,
        token_validator=validator,
        library_repository=FakeLibraryRepository(),
        refresh_schedules_repository=FakeRefreshSchedulesRepository(),
        audit_repository=FakeAuditRepository(),
    )
    client = TestClient(app)

    response = client.delete(_path(client, psn_routes.psn_unlink), headers=_bearer(token))

    assert response.status_code == HTTPStatus.NO_CONTENT
    assert agent_factory.calls == [(sub, None)]


async def test_moving_a_storage_device_between_consoles_touches_only_the_storage_devices_table():
    identity_sub = new_identity_sub()
    device_id = new_storage_device_id()
    console_id = new_console_id()
    capacity_gb = new_size_gb()
    pool = FakePool(
        fetchone_results=[(device_id, console_id, lowercase_token(), StorageDeviceKind.USB, capacity_gb, new_size_gb())]
    )
    repo = CollectionsRepository(pool)

    device = await repo.set_storage_device_attachment(identity_sub, device_id, console_id)

    assert device is not None
    assert device.console_id == console_id
    assert [call for conn in pool.connections for call in conn.executed] == [
        (SET_STORAGE_DEVICE_ATTACHMENT_SQL, (console_id, identity_sub, device_id)),
        (GET_STORAGE_DEVICE_SQL, (identity_sub, device_id)),
    ]
