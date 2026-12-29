from __future__ import annotations

from ipaddress import ip_address
from typing import Any, Final
from urllib.parse import urlsplit

from fastapi.datastructures import Headers
from opentelemetry.trace import Span

from curator.http_headers import FORWARDED_FOR_HEADER
from curator.token_validation import TokenClaims

USER_ATTRIBUTE: Final = "enduser.id"
CLIENT_ATTRIBUTE: Final = "oauth.client.id"
TOKEN_ATTRIBUTE: Final = "oauth.token.id"
ADDRESS_ATTRIBUTE: Final = "client.address"


def name_caller(span: Span, claims: TokenClaims) -> None:
    named = {
        USER_ATTRIBUTE: claims.sub,
        CLIENT_ATTRIBUTE: claims.client_id,
        TOKEN_ATTRIBUTE: claims.token_id,
    }
    span.set_attributes({attribute: value for attribute, value in named.items() if value is not None})


def name_address(span: Span, scope: dict[str, Any]) -> None:
    forwarded = Headers(scope=scope).getlist(FORWARDED_FOR_HEADER)
    if not forwarded:
        return
    address = _without_port(forwarded[-1].rpartition(",")[-1].strip())
    if address is not None:
        span.set_attribute(ADDRESS_ATTRIBUTE, address)


def _without_port(entry: str) -> str | None:
    if _is_address(entry):
        return entry
    try:
        host = urlsplit(f"//{entry}").hostname
    except ValueError:
        return None
    return host if host is not None and _is_address(host) else None


def _is_address(text: str) -> bool:
    try:
        ip_address(text)
    except ValueError:
        return False
    return True
