from __future__ import annotations

from enum import StrEnum
from typing import Final


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


AAA_TIER_PARAM: Final = "aaaTier"
CATEGORY_ID_PARAM: Final = "categoryId"
FRANCHISE_PARAM: Final = "franchise"
GENRE_PARAM: Final = "genre"
HIDDEN_PARAM: Final = "hidden"
KIND_PARAM: Final = "kind"
LIMIT_PARAM: Final = "limit"
OFFSET_PARAM: Final = "offset"
SEARCH_PARAM: Final = "q"
SORT_PARAM: Final = "sort"
SORT_DIR_PARAM: Final = "sortDir"

NO_OFFSET: Final = 0

SQL_ORDER: Final = {SortDirection.ASC: "ASC", SortDirection.DESC: "DESC"}
