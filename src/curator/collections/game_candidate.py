from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class SizeSource(StrEnum):
    MEASURED = "measured"
    DOWNLOAD = "download"
    ESTIMATED = "estimated"
    CAPPED_DEFAULT = "capped_default"
    DEFAULT = "default"


@dataclass(frozen=True, slots=True)
class GameCandidate:
    game_id: str
    title: str
    genre: str | None
    aaa_tier: str | None
    franchise: str | None
    composite_score: float | None
    rank_score: int
    size_gb: float
    percent_completed: int | None = None
    size_source: SizeSource = SizeSource.DEFAULT
