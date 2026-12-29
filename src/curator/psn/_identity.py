from __future__ import annotations

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from curator.psn.session import PsnSession

PROFILE_URI: Final = "https://m.np.playstation.com/api/userProfile/v1/internal/users"
LEGACY_PROFILE_URI: Final = "https://us-prof.np.community.playstation.net/userProfile/v1/users"
MY_ACCOUNT_URL: Final = "https://dms.api.playstation.com/api/v1/devices/accounts/me"

ACCOUNT_ID_KEY: Final = "accountId"
ONLINE_ID_KEY: Final = "onlineId"
PROFILE_KEY: Final = "profile"
FIELDS_PARAM: Final = "fields"
SELF_PATH_ID: Final = "me"
PROFILES_SEGMENT: Final = "profiles"
LEGACY_PROFILE_SEGMENT: Final = "profile2"
NO_ONLINE_ID_MESSAGE: Final = "PSN reports no online id for this account."


def profiles_url(account_id: str) -> str:
    return f"{PROFILE_URI}/{account_id}/{PROFILES_SEGMENT}"


def legacy_profile_url(online_id: str) -> str:
    return f"{LEGACY_PROFILE_URI}/{online_id}/{LEGACY_PROFILE_SEGMENT}"


async def own_account_id(session: PsnSession) -> str:
    response = await session.get(MY_ACCOUNT_URL)
    return str(response.json()[ACCOUNT_ID_KEY])


async def account_id_for(session: PsnSession, online_id: str | None, account_id: str | None) -> str:
    if account_id is not None:
        return account_id
    if online_id is not None:
        response = await session.get(legacy_profile_url(online_id), params={FIELDS_PARAM: ACCOUNT_ID_KEY})
        return str(response.json()[PROFILE_KEY][ACCOUNT_ID_KEY])
    return await own_account_id(session)


async def online_id_for(session: PsnSession, account_id: str) -> str | None:
    data = (await session.get(profiles_url(account_id))).json()
    online_id = data.get(ONLINE_ID_KEY)
    return str(online_id) if online_id is not None else None


async def target_online_id(session: PsnSession, online_id: str | None, account_id: str | None) -> str:
    if online_id is not None:
        return online_id
    if account_id is not None:
        resolved = await online_id_for(session, account_id)
    else:
        resolved = await online_id_for(session, await own_account_id(session))
    if resolved is None:
        raise LookupError(NO_ONLINE_ID_MESSAGE)
    return resolved


async def path_account_id(session: PsnSession, online_id: str | None, account_id: str | None) -> str:
    if online_id is None and account_id is None:
        return SELF_PATH_ID
    return await account_id_for(session, online_id, account_id)
