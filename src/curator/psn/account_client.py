from __future__ import annotations

import base64
import binascii
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any, Final

import pycountry

from curator.psn._identity import (
    ACCOUNT_ID_KEY,
    FIELDS_PARAM,
    MY_ACCOUNT_URL,
    ONLINE_ID_KEY,
    PROFILE_KEY,
    legacy_profile_url,
    profiles_url,
)
from curator.psn.session import PsnSession

ACCOUNT_ME_URL: Final = "https://accounts.api.playstation.com/api/v1/accounts/me"

EMAIL_ADDRESSES_KEY: Final = "emailAddresses"
ADDRESS_KEY: Final = "address"
IS_MAIN_KEY: Final = "isMain"
IS_VERIFIED_KEY: Final = "isVerified"
SIGNIN_ID_KEY: Final = "signinId"
NP_ID_KEY: Final = "npId"
NP_ID_ENCODING: Final = "utf-8"
ALPHA_2_LENGTH: Final = 2


@dataclass(frozen=True, slots=True)
class Account:
    account_id: str
    online_id: str
    region: str | None = None


def _primary_email_entry(account: Any) -> dict[str, Any] | None:
    if not isinstance(account, dict):
        return None
    emails = account.get(EMAIL_ADDRESSES_KEY)
    if isinstance(emails, list):
        entries = [entry for entry in emails if isinstance(entry, dict) and entry.get(ADDRESS_KEY)]
        chosen = next((entry for entry in entries if entry.get(IS_MAIN_KEY)), None) or next(iter(entries), None)
        if chosen is not None:
            return chosen
    signin = account.get(SIGNIN_ID_KEY)
    if isinstance(signin, str) and signin:
        return {ADDRESS_KEY: signin}
    return None


def _primary_email(account: Any) -> str | None:
    entry = _primary_email_entry(account)
    return str(entry[ADDRESS_KEY]) if entry is not None else None


def _region_from_npid(npid: str | None) -> str | None:
    if npid is None:
        return None
    try:
        decoded = base64.b64decode(npid).decode(NP_ID_ENCODING)
    except binascii.Error, UnicodeDecodeError:
        return None
    if "@" not in decoded or "." not in decoded:
        return None
    code = decoded.rsplit(".", 1)[-1]
    if len(code) != ALPHA_2_LENGTH or not code.isalpha():
        return None
    country = pycountry.countries.get(alpha_2=code.upper())
    return country.name if country is not None else None


class AccountClient:
    def __init__(self, session: PsnSession) -> None:
        self._session = session

    async def whoami(self) -> Account:
        return await self._session.run_with_reauth(self._whoami)

    async def _whoami(self) -> Account:
        account_id = await self._native_own_account_id()
        online_id = (await self._session.get(profiles_url(account_id))).json()[ONLINE_ID_KEY]
        profile = (await self._session.get(legacy_profile_url(online_id), params={FIELDS_PARAM: NP_ID_KEY})).json()
        npid = (profile.get(PROFILE_KEY) or {}).get(NP_ID_KEY)
        return Account(account_id=account_id, online_id=online_id, region=_region_from_npid(npid))

    async def account_email(self) -> str | None:
        return await self._session.run_with_reauth(self._account_email)

    async def _account_email(self) -> str | None:
        response = await self._session.get(ACCOUNT_ME_URL)
        return _primary_email(response.json())

    async def account_email_verified(self) -> tuple[str, bool] | None:
        return await self._session.run_with_reauth(self._account_email_verified)

    async def _account_email_verified(self) -> tuple[str, bool] | None:
        response = await self._session.get(ACCOUNT_ME_URL)
        entry = _primary_email_entry(response.json())
        if entry is None:
            return None
        return str(entry[ADDRESS_KEY]), bool(entry.get(IS_VERIFIED_KEY))

    async def _native_own_account_id(self) -> str:
        response = await self._session.get(MY_ACCOUNT_URL)
        return str(response.json()[ACCOUNT_ID_KEY])


type AccountClientFactory = Callable[[str], Coroutine[Any, Any, AccountClient]]
