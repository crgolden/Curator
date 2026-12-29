from __future__ import annotations

from enum import StrEnum
from typing import Final


class ContentKind(StrEnum):
    GAME = "game"
    MEDIA_APP = "media_app"
    ADD_ON = "add_on"
    DEMO = "demo"
    SOUNDTRACK = "soundtrack"
    THEME = "theme"
    SUBSCRIPTION = "subscription"


class CatalogKind(StrEnum):
    GAME = "game"
    MEDIA_APP = "media_app"
    ADD_ON = "add_on"
    DEMO = "demo"
    SOUNDTRACK = "soundtrack"
    THEME = "theme"
    SUBSCRIPTION = "subscription"
    ALL = "all"


CONTENT_KINDS: Final = tuple(ContentKind)

BROWSABLE_KIND_SQL: Final = "(g.content_kind IS NULL OR g.content_kind = 'game')"

EVERY_KIND_SQL: Final = "TRUE"
