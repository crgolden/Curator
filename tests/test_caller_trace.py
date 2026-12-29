from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import SpanKind

from curator.caller_trace import (
    ADDRESS_ATTRIBUTE,
    CLIENT_ATTRIBUTE,
    TOKEN_ATTRIBUTE,
    USER_ATTRIBUTE,
    name_address,
    name_caller,
)
from curator.deps import require_bearer
from curator.http_headers import AUTHORIZATION_HEADER, BEARER_SCHEME, FORWARDED_FOR_HEADER
from curator.testing.generated import (
    lowercase_token,
    new_identity_sub,
    new_ipv4_address,
    new_ipv6_address,
    new_opaque_token,
    new_port,
    new_utc_instant,
)
from curator.token_validation import TokenClaims


def _claims(*, client_id: str | None = None, token_id: str | None = None) -> TokenClaims:
    return TokenClaims(
        sub=new_identity_sub(),
        email=None,
        iat=new_utc_instant(),
        scopes=(),
        client_id=client_id,
        token_id=token_id,
    )


def _traced() -> tuple[TracerProvider, InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    return provider, exporter


def _attributes_of_the_only_span(exporter: InMemorySpanExporter) -> Mapping[str, Any]:
    (span,) = exporter.get_finished_spans()
    assert span.attributes is not None
    return span.attributes


def _recorded_address(*forwarded: str) -> Any:
    provider, exporter = _traced()
    app = FastAPI()
    path = f"/{lowercase_token()}"
    app.add_api_route(path, lambda: None)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, server_request_hook=name_address)

    TestClient(app).get(path, headers=[(FORWARDED_FOR_HEADER, value) for value in forwarded])

    (request_span,) = [span for span in exporter.get_finished_spans() if span.kind is SpanKind.SERVER]
    assert request_span.attributes is not None
    return request_span.attributes.get(ADDRESS_ATTRIBUTE)


def test_the_trace_names_the_user_the_client_and_the_token() -> None:
    claims = _claims(client_id=lowercase_token(), token_id=str(uuid4()))
    provider, exporter = _traced()

    with provider.get_tracer(lowercase_token()).start_as_current_span(lowercase_token()) as span:
        name_caller(span, claims)

    assert _attributes_of_the_only_span(exporter) == {
        USER_ATTRIBUTE: claims.sub,
        CLIENT_ATTRIBUTE: claims.client_id,
        TOKEN_ATTRIBUTE: claims.token_id,
    }


def test_a_token_without_a_client_or_an_id_names_only_the_user() -> None:
    claims = _claims()
    provider, exporter = _traced()

    with provider.get_tracer(lowercase_token()).start_as_current_span(lowercase_token()) as span:
        name_caller(span, claims)

    assert _attributes_of_the_only_span(exporter) == {USER_ATTRIBUTE: claims.sub}


async def test_a_caller_refused_for_its_scope_is_still_named_on_the_trace() -> None:
    claims = _claims()
    validator = SimpleNamespace(validate=lambda _token: claims)
    request: Any = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(token_validator=validator)),
        headers={AUTHORIZATION_HEADER: f"{BEARER_SCHEME} {new_opaque_token()}"},
    )
    provider, exporter = _traced()

    with (
        provider.get_tracer(lowercase_token()).start_as_current_span(lowercase_token()),
        pytest.raises(HTTPException) as refused,
    ):
        await require_bearer(request)

    assert refused.value.status_code == HTTPStatus.FORBIDDEN
    assert _attributes_of_the_only_span(exporter)[USER_ATTRIBUTE] == claims.sub


def test_the_trace_records_the_address_the_front_end_added_and_not_one_the_caller_sent() -> None:
    address = new_ipv4_address()

    assert _recorded_address(f"{new_ipv4_address()}, {address}:{new_port()}") == address


def test_the_last_of_several_forwarded_headers_is_the_one_recorded() -> None:
    address = new_ipv4_address()

    assert _recorded_address(new_ipv4_address(), address) == address


def test_an_ipv6_address_is_recorded_with_its_port_removed() -> None:
    address = new_ipv6_address()

    assert _recorded_address(f"[{address}]:{new_port()}") == address


def test_an_ipv6_address_without_a_port_is_recorded_whole() -> None:
    address = new_ipv6_address()

    assert _recorded_address(address) == address


def test_a_forwarded_value_that_is_no_address_is_not_recorded() -> None:
    sent = lowercase_token()

    assert _recorded_address(sent) != sent


def test_a_forwarded_value_that_cannot_be_parsed_does_not_fail_the_request() -> None:
    sent = f"[{lowercase_token()}"

    assert _recorded_address(sent) != sent
