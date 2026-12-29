from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Final

TRADEMARK_SYMBOLS: Final = "™®©"
TRADEMARK_LETTERS: Final = "TM"
SPACE: Final = " "
COMPATIBILITY_DECOMPOSITION: Final = "NFKD"
NON_SPACING_MARK: Final = "Mn"

RE_TRADEMARK_SYMBOLS: Final = re.compile(f"[{TRADEMARK_SYMBOLS}]")
RE_TRADEMARK_LETTERS: Final = re.compile(rf"{TRADEMARK_LETTERS}\b")
RE_EMPTY_PARENTHESES: Final = re.compile(r"\(\s*\)")
RE_WHITESPACE: Final = re.compile(r"\s+")


def normalize_name(name: str | None) -> str | None:
    if name is None:
        return None
    decomposed = unicodedata.normalize(COMPATIBILITY_DECOMPOSITION, name)
    stripped = "".join(char for char in decomposed if unicodedata.category(char) != NON_SPACING_MARK)
    for marker in (RE_TRADEMARK_SYMBOLS, RE_TRADEMARK_LETTERS, RE_EMPTY_PARENTHESES):
        stripped = marker.sub("", stripped)
    return RE_WHITESPACE.sub(SPACE, stripped).strip() or None


def normalized_title(name: str) -> str:
    return name.strip().lower()


def edition_family(name: str, edition_keywords: Iterable[str]) -> str:
    family = name.lower()
    for keyword in edition_keywords:
        family = family.replace(keyword, "")
    return RE_WHITESPACE.sub(SPACE, family).strip()
