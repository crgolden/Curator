from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from curator.psn.session import PsnSession

GRAPHQL_URL: Final = "https://m.np.playstation.com/api/graphql/v1/op"

OPERATION_NAME_PARAM: Final = "operationName"
VARIABLES_PARAM: Final = "variables"
EXTENSIONS_PARAM: Final = "extensions"
PERSISTED_QUERY_KEY: Final = "persistedQuery"
VERSION_KEY: Final = "version"
SHA256_HASH_KEY: Final = "sha256Hash"

DATA_KEY: Final = "data"
ERRORS_KEY: Final = "errors"
MESSAGE_KEY: Final = "message"
UNKNOWN_ERROR_DETAIL: Final = "unknown error"
QUERY_FAILED_MESSAGE: Final = "PSN GraphQL '{operation_name}' failed: {detail}"


def persisted_query_params(operation_name: str, variables: dict[str, Any], sha256_hash: str) -> dict[str, str]:
    return {
        OPERATION_NAME_PARAM: operation_name,
        VARIABLES_PARAM: json.dumps(variables),
        EXTENSIONS_PARAM: json.dumps({PERSISTED_QUERY_KEY: {VERSION_KEY: 1, SHA256_HASH_KEY: sha256_hash}}),
    }


async def run_persisted_query(
    session: PsnSession,
    operation: tuple[str, str],
    variables: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    check_errors: bool = True,
) -> dict[str, Any]:
    operation_name, sha256_hash = operation
    params = persisted_query_params(operation_name, variables, sha256_hash)
    response: dict[str, Any] = (await session.get(GRAPHQL_URL, params=params, headers=headers)).json()
    if check_errors and response.get(ERRORS_KEY):
        first_error, *_ = response[ERRORS_KEY]
        detail = first_error.get(MESSAGE_KEY, UNKNOWN_ERROR_DETAIL).strip()
        raise RuntimeError(QUERY_FAILED_MESSAGE.format(operation_name=operation_name, detail=detail))
    return response
