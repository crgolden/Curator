from __future__ import annotations

import json
import uuid
from datetime import datetime
from http import HTTPStatus

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from audit_fakes import RecordingAuditRepository
from curator import (
    catalog_routes,
    collections_routes,
    consoles_routes,
    devices_routes,
    enrichment_keys_routes,
    enrichment_routes,
    identity_routes,
    library_routes,
    me_routes,
    measured_sizes_routes,
    preferences_routes,
    presence_routes,
    profile_routes,
    ps_plus_routes,
    psn_routes,
    refresh_schedules_routes,
    social_routes,
    storage_devices_routes,
    trophy_routes,
)
from curator.app import create_app
from curator.deps import require_bearer
from curator.http_headers import BEARER_SCHEME, WWW_AUTHENTICATE_HEADER
from curator.me_routes import MeResponse
from curator.openapi_responses import error_detail
from curator.persistence.crypto import TokenCrypto
from curator.persistence.repository import LinkRecord
from curator.psn_routes import LinkRequest
from curator.testing.generated import (
    new_account_id,
    new_email_address,
    new_identity_sub,
    new_opaque_token,
    new_short_interval,
    new_utc_instant,
)
from curator.testing.path_parameters import ALLOWED_PATH_PARAMETERS
from curator.token_response import ACCESS_TOKEN_KEY, REFRESH_TOKEN_KEY
from curator.token_validation import AUTHORITY_UNAVAILABLE_DETAIL, AuthorityUnavailableError, TokenClaims
from test_routes import (
    FakeAgentFactory,
    FakeLibraryRepository,
    FakeRefreshSchedulesRepository,
    FakeRepository,
    FakeTokenValidator,
    _bearer,
    _build,
    _claims,
    _make_settings,
)

_BEARER_REQUIRED_HANDLERS = [
    me_routes.me,
    me_routes.delete_me,
    me_routes.get_my_actions,
    psn_routes.psn_link,
    psn_routes.psn_unlink,
    catalog_routes.genre_vocabulary_drift,
    catalog_routes.backfill_catalog,
    catalog_routes.walk_ps_plus_catalog,
    enrichment_routes.start_enrichment_run,
    enrichment_routes.cancel_enrichment_run,
    enrichment_routes.get_latest_enrichment_run,
    enrichment_routes.get_enrichment_run_status,
    library_routes.manual_add_candidates,
    library_routes.search_store_for_manual_add,
    library_routes.add_manual_game,
    library_routes.remove_manual_game,
    library_routes.get_library_genres,
    library_routes.get_library,
    library_routes.hide_game,
    library_routes.unhide_game,
    library_routes.refresh_library,
    library_routes.get_library_refresh_status,
    collections_routes.preview_collection,
    collections_routes.save_definition,
    collections_routes.list_definitions,
    collections_routes.list_followed_collections,
    collections_routes.get_definition,
    collections_routes.get_definition_items,
    collections_routes.remove_definition_item,
    collections_routes.update_definition,
    collections_routes.set_visibility,
    collections_routes.delete_definition,
    collections_routes.follow_definition,
    collections_routes.unfollow_definition,
    collections_routes.run_definition,
    consoles_routes.create_console,
    consoles_routes.list_consoles,
    consoles_routes.get_console,
    consoles_routes.update_console,
    consoles_routes.delete_console,
    consoles_routes.link_console_device,
    consoles_routes.unlink_console_device,
    consoles_routes.get_console_installs,
    consoles_routes.get_console_install_map,
    consoles_routes.set_console_install,
    storage_devices_routes.create_storage_device,
    storage_devices_routes.list_storage_devices,
    storage_devices_routes.get_storage_device,
    storage_devices_routes.update_storage_device,
    storage_devices_routes.delete_storage_device,
    storage_devices_routes.attach_storage_device,
    storage_devices_routes.detach_storage_device,
    storage_devices_routes.get_storage_device_installs,
    storage_devices_routes.set_storage_device_install,
    measured_sizes_routes.list_measured_sizes,
    measured_sizes_routes.set_measured_size,
    trophy_routes.get_trophy_summary,
    trophy_routes.get_trophy_titles,
    trophy_routes.get_title_trophies,
    trophy_routes.get_trophy_groups,
    preferences_routes.get_psn_preferences,
    preferences_routes.set_psn_preferences,
    identity_routes.get_identity,
    presence_routes.get_presence,
    devices_routes.get_devices,
    enrichment_keys_routes.get_enrichment_key_status,
    enrichment_keys_routes.set_enrichment_key,
    enrichment_keys_routes.delete_enrichment_key,
    profile_routes.get_my_profile_settings,
    profile_routes.set_my_profile_settings,
    profile_routes.list_profile_link_sites,
    profile_routes.get_my_profile_links,
    profile_routes.set_my_profile_link,
    profile_routes.delete_my_profile_link,
    profile_routes.get_user_profile,
    profile_routes.follow_user,
    profile_routes.unfollow_user,
    profile_routes.get_followers,
    profile_routes.get_following,
    profile_routes.get_user_library_genres,
    profile_routes.get_user_library,
    profile_routes.get_user_collections,
    refresh_schedules_routes.get_refresh_schedule,
    refresh_schedules_routes.set_refresh_schedule,
    refresh_schedules_routes.delete_refresh_schedule,
    ps_plus_routes.get_ps_plus_rotation,
    ps_plus_routes.get_ps_plus_rotation_summary,
    social_routes.list_friend_requests,
    social_routes.send_friend_request,
    social_routes.accept_friend,
    social_routes.remove_friend,
    social_routes.create_chat_group,
    social_routes.rename_chat_group,
    social_routes.invite_to_chat_group,
    social_routes.leave_chat_group,
]


def _dependency_calls(dependant):
    yield dependant.call
    for sub_dependant in dependant.dependencies:
        yield from _dependency_calls(sub_dependant)


def _effective_routes(app):
    return [context.route for context in iter_route_contexts(app.routes)]


def _reaches_require_bearer(route) -> bool:
    dependant = getattr(route, "dependant", None)
    return dependant is not None and any(call is require_bearer for call in _dependency_calls(dependant))


def _unlisted_bearer_routes(app) -> list[str]:
    listed = set(_BEARER_REQUIRED_HANDLERS)
    return [
        f"{'/'.join(sorted(route.methods))} {route.path}"
        for route in _effective_routes(app)
        if _reaches_require_bearer(route) and route.endpoint not in listed
    ]


def _route_for(app, handler):
    return next(route for route in _effective_routes(app) if getattr(route, "endpoint", None) is handler)


def _request_line_for(app, handler) -> tuple[str, str]:
    route = _route_for(app, handler)
    (method,) = route.methods
    parameters = {name: uuid.uuid4().hex for name in route.param_convertors}
    return method, app.url_path_for(handler.__name__, **parameters)


def _path_parameter_names(app) -> set[str]:
    return {name for route in _effective_routes(app) for name in getattr(route, "param_convertors", {})}


def test_every_route_behind_require_bearer_is_listed_in_bearer_required_handlers():
    client, *_ = _build()

    assert _unlisted_bearer_routes(client.app) == []


class RecordingRepository(FakeRepository):
    def __init__(self) -> None:
        super().__init__()
        self.all_subs_seen: list[str] = []

    async def upsert_user(self, sub):
        self.all_subs_seen.append(sub)
        return await super().upsert_user(sub)

    async def touch_login(self, sub):
        self.all_subs_seen.append(sub)
        return await super().touch_login(sub)

    async def get_link(self, sub):
        self.all_subs_seen.append(sub)
        return await super().get_link(sub)

    async def upsert_link(
        self, sub, token_response_enc, access_token_expires_at, refresh_token_expires_at, psn_account_id=None
    ):
        self.all_subs_seen.append(sub)
        return await super().upsert_link(
            sub,
            token_response_enc,
            access_token_expires_at,
            refresh_token_expires_at,
            psn_account_id=psn_account_id,
        )

    async def set_link_account(self, sub, psn_account_id):
        self.all_subs_seen.append(sub)
        return await super().set_link_account(sub, psn_account_id)

    async def touch_link_verified(self, sub):
        self.all_subs_seen.append(sub)
        return await super().touch_link_verified(sub)

    async def delete_link(self, sub):
        self.all_subs_seen.append(sub)
        return await super().delete_link(sub)


def _seed_custom_link(
    repo: RecordingRepository, crypto: TokenCrypto, sub: str, account_id: str, verified_at: datetime
) -> LinkRecord:
    encrypted = crypto.encrypt(
        json.dumps({ACCESS_TOKEN_KEY: new_opaque_token(), REFRESH_TOKEN_KEY: new_opaque_token()}).encode()
    )
    record = LinkRecord(
        psn_account_id=account_id,
        token_response_enc=encrypted,
        access_token_expires_at=new_utc_instant(),
        refresh_token_expires_at=new_utc_instant(),
        linked_at=verified_at,
        updated_at=verified_at,
        last_verified_at=verified_at,
    )
    repo.links[sub] = record
    return record


@pytest.mark.parametrize("handler", _BEARER_REQUIRED_HANDLERS, ids=lambda handler: handler.__name__)
def test_bearer_required_routes_reject_missing_authorization_header(handler):
    client, *_ = _build()
    method, path = _request_line_for(client.app, handler)

    response = client.request(method, path)

    assert response.status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize("handler", _BEARER_REQUIRED_HANDLERS, ids=lambda handler: handler.__name__)
def test_bearer_required_routes_reject_garbage_token(handler):
    client, *_ = _build()
    method, path = _request_line_for(client.app, handler)

    response = client.request(method, path, headers=_bearer(uuid.uuid4().hex))

    assert response.status_code == HTTPStatus.UNAUTHORIZED
    assert response.headers.get(WWW_AUTHENTICATE_HEADER) == BEARER_SCHEME


@pytest.mark.parametrize("handler", _BEARER_REQUIRED_HANDLERS, ids=lambda handler: handler.__name__)
def test_bearer_required_routes_document_the_bearer_refusals(handler):
    client, *_ = _build()
    route = _route_for(client.app, handler)

    documented = set(route.responses)

    assert {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN, HTTPStatus.SERVICE_UNAVAILABLE} <= documented


class UnreachableAuthorityValidator:
    def validate(self, token: str) -> TokenClaims:
        raise AuthorityUnavailableError(AUTHORITY_UNAVAILABLE_DETAIL)


@pytest.mark.parametrize("handler", _BEARER_REQUIRED_HANDLERS, ids=lambda handler: handler.__name__)
def test_bearer_required_routes_answer_503_when_identity_cannot_be_reached(handler):
    client, *_ = _build(token_validator=UnreachableAuthorityValidator())
    method, path = _request_line_for(client.app, handler)

    response = client.request(method, path, headers=_bearer(uuid.uuid4().hex))

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert WWW_AUTHENTICATE_HEADER not in response.headers
    assert error_detail(response.json()) == AUTHORITY_UNAVAILABLE_DETAIL


def test_cross_user_isolation_between_two_established_callers():
    repo = RecordingRepository()
    crypto = TokenCrypto(TokenCrypto.generate_key())
    sub_a, sub_b = new_identity_sub(), new_identity_sub()
    sub_b_account_id = new_account_id()
    relinked_account_id = new_account_id()
    sub_a_verified_at = new_utc_instant()
    _seed_custom_link(repo, crypto, sub_a, account_id=new_account_id(), verified_at=sub_a_verified_at)
    sub_b_link = _seed_custom_link(repo, crypto, sub_b, account_id=sub_b_account_id, verified_at=new_utc_instant())
    email_a = new_email_address()
    token_a = new_opaque_token()

    agent_factory = FakeAgentFactory(repo, crypto)
    agent_factory.email_info = (email_a, True)
    validator = FakeTokenValidator()
    validator.register(token_a, _claims(sub=sub_a, email=email_a, iat=sub_a_verified_at + new_short_interval()))
    app = create_app(
        _make_settings(),
        repository=repo,
        token_crypto=crypto,
        agent_factory=agent_factory,
        token_validator=validator,
        audit_repository=RecordingAuditRepository(),
    )
    app.state.library_repository = FakeLibraryRepository()
    app.state.refresh_schedules_repository = FakeRefreshSchedulesRepository()
    client = TestClient(app)
    me_path = app.url_path_for(me_routes.me.__name__)
    link_path = app.url_path_for(psn_routes.psn_link.__name__)
    relink_npsso = uuid.uuid4().hex

    me_response = client.get(me_path, headers=_bearer(token_a))
    assert me_response.status_code == HTTPStatus.OK
    assert repo.delete_calls == []

    baseline = len(repo.all_subs_seen)

    me_body = MeResponse.model_validate(me_response.json())
    assert me_body.sub == sub_a
    assert me_body.linked is True
    assert repo.links[sub_b].psn_account_id == sub_b_account_id

    delete_response = client.delete(link_path, headers=_bearer(token_a))
    assert delete_response.status_code == HTTPStatus.NO_CONTENT
    assert repo.delete_calls == [sub_a]
    assert sub_b in repo.links
    assert repo.links[sub_b].psn_account_id == sub_b_account_id
    assert repo.links[sub_b].access_token_expires_at == sub_b_link.access_token_expires_at
    assert repo.links[sub_b].refresh_token_expires_at == sub_b_link.refresh_token_expires_at

    agent_factory.account_id = relinked_account_id
    link_response = client.post(link_path, json=LinkRequest(npsso=relink_npsso).model_dump(), headers=_bearer(token_a))
    assert link_response.status_code == HTTPStatus.OK
    assert agent_factory.calls[-1] == (sub_a, relink_npsso)
    assert repo.set_link_account_calls[-1] == (sub_a, relinked_account_id)

    assert repo.links[sub_b].psn_account_id == sub_b_account_id
    assert repo.links[sub_b].access_token_expires_at == sub_b_link.access_token_expires_at

    subs_touched_by_a = set(repo.all_subs_seen[baseline:])
    assert subs_touched_by_a == {sub_a}


def test_no_route_exposes_a_caller_suppliable_user_identifier_path_parameter():
    client, *_ = _build()

    assert _path_parameter_names(client.app) == ALLOWED_PATH_PARAMETERS
