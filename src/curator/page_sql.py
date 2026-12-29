from __future__ import annotations

from typing import Final

TITLE_SEARCH_CONDITION: Final = "g.canonical_title ILIKE %s"
GENRE_CONDITION: Final = "gen.name = %s"
CONDITION_SEPARATOR: Final = " AND "
SEARCH_PATTERN: Final = "%{}%"
UNRESOLVED_LAST: Final = " NULLS LAST"
PAGE_WINDOW: Final = "LIMIT %s OFFSET %s"
