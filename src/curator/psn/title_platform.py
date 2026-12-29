from __future__ import annotations

from enum import StrEnum
from typing import Final


class ConsolePlatform(StrEnum):
    PS5 = "PS5"
    PS4 = "PS4"
    PS3 = "PS3"
    PSVITA = "PSVITA"
    PSP = "PSP"
    PS2 = "PS2"
    PS1 = "PS1"


CONSOLE_PLATFORM_IDS: Final = tuple(ConsolePlatform)

UNEXPECTED_PLATFORM_MESSAGE: Final = "Unexpected console platform stored in the database: {!r}"
PLATFORM_VOCABULARY_MESSAGE: Final = "platform must be one of {}."
QUOTED_PLATFORM: Final = '"{}"'
PLATFORM_SEPARATOR: Final = ", "

_PLATFORM_BY_TITLE_ID_PREFIX: Final[dict[str, ConsolePlatform]] = {
    "PPSA": ConsolePlatform.PS5,
    "CUSA": ConsolePlatform.PS4,
    "BLUS": ConsolePlatform.PS3,
    "BLES": ConsolePlatform.PS3,
    "BLJM": ConsolePlatform.PS3,
    "BLJS": ConsolePlatform.PS3,
    "BCUS": ConsolePlatform.PS3,
    "BCES": ConsolePlatform.PS3,
    "BCJS": ConsolePlatform.PS3,
    "BCAS": ConsolePlatform.PS3,
    "NPUB": ConsolePlatform.PS3,
    "NPEB": ConsolePlatform.PS3,
    "NPJB": ConsolePlatform.PS3,
    "NPHB": ConsolePlatform.PS3,
    "NPUA": ConsolePlatform.PS3,
    "NPEA": ConsolePlatform.PS3,
    "NPJA": ConsolePlatform.PS3,
    "NPHA": ConsolePlatform.PS3,
    "NPUO": ConsolePlatform.PS3,
    "NPEO": ConsolePlatform.PS3,
    "NPUX": ConsolePlatform.PS3,
    "NPEX": ConsolePlatform.PS3,
    "PCSA": ConsolePlatform.PSVITA,
    "PCSB": ConsolePlatform.PSVITA,
    "PCSC": ConsolePlatform.PSVITA,
    "PCSD": ConsolePlatform.PSVITA,
    "PCSE": ConsolePlatform.PSVITA,
    "PCSF": ConsolePlatform.PSVITA,
    "PCSG": ConsolePlatform.PSVITA,
    "PCSH": ConsolePlatform.PSVITA,
    "VLUS": ConsolePlatform.PSVITA,
    "VCUS": ConsolePlatform.PSVITA,
    "VCJS": ConsolePlatform.PSVITA,
    "VCAS": ConsolePlatform.PSVITA,
    "NPVA": ConsolePlatform.PSVITA,
    "NPVB": ConsolePlatform.PSVITA,
    "NPVC": ConsolePlatform.PSVITA,
    "NPVX": ConsolePlatform.PSVITA,
    "UCUS": ConsolePlatform.PSP,
    "UCES": ConsolePlatform.PSP,
    "UCJS": ConsolePlatform.PSP,
    "UCAS": ConsolePlatform.PSP,
    "ULUS": ConsolePlatform.PSP,
    "ULES": ConsolePlatform.PSP,
    "ULJM": ConsolePlatform.PSP,
    "ULJS": ConsolePlatform.PSP,
    "NPUG": ConsolePlatform.PSP,
    "NPEG": ConsolePlatform.PSP,
    "NPJG": ConsolePlatform.PSP,
    "NPHG": ConsolePlatform.PSP,
    "NPUZ": ConsolePlatform.PSP,
    "NPEZ": ConsolePlatform.PSP,
    "NPJZ": ConsolePlatform.PSP,
}

_NON_TITLE_PREFIXES: Final[frozenset[str]] = frozenset(
    {"SUBC", "SCEA", "NPIA", "NPUP", "NPEP", "NPJP", "NPUK", "NPEK", "NPXS", "PSNP"}
)

_PREFIX_LENGTH: Final = 4


def console_platform(value: str) -> ConsolePlatform:
    if value not in CONSOLE_PLATFORM_IDS:
        raise ValueError(UNEXPECTED_PLATFORM_MESSAGE.format(value))
    return ConsolePlatform(value)


def platform_vocabulary_message() -> str:
    accepted = PLATFORM_SEPARATOR.join(QUOTED_PLATFORM.format(platform) for platform in CONSOLE_PLATFORM_IDS)
    return PLATFORM_VOCABULARY_MESSAGE.format(accepted)


def platform_for_title_id(title_id: str | None) -> ConsolePlatform | None:
    prefix = _prefix(title_id)
    if prefix is None or prefix in _NON_TITLE_PREFIXES:
        return None
    return _PLATFORM_BY_TITLE_ID_PREFIX.get(prefix)


def is_non_title_entitlement(title_id: str | None) -> bool:
    prefix = _prefix(title_id)
    return prefix is not None and prefix in _NON_TITLE_PREFIXES


def _prefix(title_id: str | None) -> str | None:
    if title_id is None or not title_id.strip():
        return None
    return title_id[:_PREFIX_LENGTH].upper()
