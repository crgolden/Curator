from __future__ import annotations

import enum
import sys
from dataclasses import dataclass, field
from typing import Final, NamedTuple

import console_io
import psycopg
from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken as FernetInvalidToken

from curator.persistence.config import resolve_setting
from curator.persistence.crypto import KEY_ENCODING, TOKEN_KEY_ENV, InvalidToken, TokenCrypto

MAIN_MODULE: Final = "__main__"
DRY_RUN_OPTION: Final = "--dry-run"
USAGE_EXIT_CODE: Final = 2
USAGE_LINE: Final = f"Usage: python db/reencrypt_tokens.py <database_url> [{DRY_RUN_OPTION}]"
MISSING_KEY_MESSAGE: Final = f"{TOKEN_KEY_ENV} is not set; cannot read the existing Fernet blobs."
REKEYED: Final = "re-keyed"
WOULD_REKEY: Final = "would re-key"
COUNTS_LINE: Final = (
    "{name}: {rekeyed_as} {rekeyed}, already AES-GCM {already_aes}, empty {empty}, unreadable {unreadable}"
)
UNREADABLE_LINE: Final = "  unreadable under both Fernet and AES-GCM: {name} {key}"
UNREADABLE_MESSAGE: Final = (
    "{total} blob(s) decrypt under neither scheme. They were written under a "
    f"different {TOKEN_KEY_ENV}; re-keying cannot recover them and the affected users must "
    "re-link. Resolve before deploying."
)
ENCRYPTED_ROWS_SQL: Final = "SELECT {primary_key}, {column} FROM {table} WHERE {column} IS NOT NULL"
REKEY_ROW_SQL: Final = "UPDATE {table} SET {column} = %s WHERE {primary_key} = %s"


class EncryptedColumns(NamedTuple):
    table: str
    primary_key: str
    columns: tuple[str, ...]


TARGETS: Final[tuple[EncryptedColumns, ...]] = (
    EncryptedColumns("psn_links", "identity_sub", ("token_response_enc",)),
    EncryptedColumns("user_enrichment_keys", "identity_sub", ("rawg_api_key_enc", "opencritic_api_key_enc")),
)


class Disposition(enum.Enum):
    REKEY = "rekey"
    ALREADY_AES = "already_aes"
    EMPTY = "empty"
    UNREADABLE = "unreadable"


@dataclass
class Counts:
    rekeyed: int = 0
    already_aes: int = 0
    empty: int = 0
    unreadable: list[str] = field(default_factory=list)


def reencrypt(database_url: str, *, dry_run: bool = False) -> dict[str, Counts]:
    crypto = TokenCrypto.from_config()
    fernet = Fernet(_fernet_key())
    results: dict[str, Counts] = {}

    with psycopg.connect(database_url) as conn:
        for table, primary_key, columns in TARGETS:
            for column in columns:
                counts = Counts()
                results[f"{table}.{column}"] = counts
                with conn.cursor() as cur:
                    cur.execute(ENCRYPTED_ROWS_SQL.format(primary_key=primary_key, column=column, table=table))
                    rows = cur.fetchall()

                for key, blob in rows:
                    disposition, plaintext = classify(bytes(blob), crypto, fernet)
                    if disposition is Disposition.EMPTY:
                        counts.empty += 1
                        continue
                    if disposition is Disposition.ALREADY_AES:
                        counts.already_aes += 1
                        continue
                    if disposition is Disposition.UNREADABLE or plaintext is None:
                        counts.unreadable.append(str(key))
                        continue

                    counts.rekeyed += 1
                    if not dry_run:
                        with conn.cursor() as cur:
                            cur.execute(
                                REKEY_ROW_SQL.format(table=table, column=column, primary_key=primary_key),
                                (crypto.encrypt(plaintext), key),
                            )

        if dry_run:
            conn.rollback()
        else:
            conn.commit()

    return results


def classify(blob: bytes, crypto: TokenCrypto, fernet: Fernet) -> tuple[Disposition, bytes | None]:
    if not blob:
        return Disposition.EMPTY, None

    try:
        crypto.decrypt(blob)
    except InvalidToken:
        pass
    else:
        return Disposition.ALREADY_AES, None

    try:
        return Disposition.REKEY, fernet.decrypt(blob)
    except FernetInvalidToken, ValueError:
        return Disposition.UNREADABLE, None


def _fernet_key() -> bytes:
    value = resolve_setting(None, env_names=(TOKEN_KEY_ENV,))
    if not value:
        raise SystemExit(MISSING_KEY_MESSAGE)
    return value.encode(KEY_ENCODING)


def main() -> None:
    arguments = [argument for argument in sys.argv[1:] if argument != DRY_RUN_OPTION]
    dry_run = DRY_RUN_OPTION in sys.argv[1:]
    if len(arguments) != 1:
        console_io.warn(USAGE_LINE)
        raise SystemExit(USAGE_EXIT_CODE)

    results = reencrypt(arguments[0], dry_run=dry_run)

    rekeyed_as = WOULD_REKEY if dry_run else REKEYED
    unreadable_total = 0
    for name, counts in results.items():
        unreadable_total += len(counts.unreadable)
        console_io.show(
            COUNTS_LINE.format(
                name=name,
                rekeyed_as=rekeyed_as,
                rekeyed=counts.rekeyed,
                already_aes=counts.already_aes,
                empty=counts.empty,
                unreadable=len(counts.unreadable),
            )
        )
        for key in counts.unreadable:
            console_io.warn(UNREADABLE_LINE.format(name=name, key=key))

    if unreadable_total:
        raise SystemExit(UNREADABLE_MESSAGE.format(total=unreadable_total))


if __name__ == MAIN_MODULE:
    main()
