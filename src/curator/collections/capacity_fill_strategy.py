from __future__ import annotations

from dataclasses import dataclass

from curator.collections.game_candidate import GameCandidate
from curator.collections.sort_order import resolve_sort_key
from curator.scoring.scoring_service import COMPOSITE_MIN


@dataclass(frozen=True, slots=True)
class StorageBin:
    bin_id: str
    capacity_gb: float


@dataclass(frozen=True, slots=True)
class MultiBinFillResult:
    installed_by_bin: dict[str, tuple[GameCandidate, ...]]
    overflow: tuple[GameCandidate, ...]
    used_gb_by_bin: dict[str, float]


def fill_capacity_multi_bin(
    candidates: list[GameCandidate],
    bins: list[StorageBin],
    *,
    routing_genres: tuple[str, ...] = (),
    sort_order: str | None = None,
) -> MultiBinFillResult:
    pool = candidates
    if routing_genres:
        allowed = {genre.lower() for genre in routing_genres}
        pool = [candidate for candidate in pool if candidate.genre is not None and candidate.genre.lower() in allowed]

    key = resolve_sort_key(
        sort_order, default=lambda candidate: (candidate.rank_score, candidate.composite_score or COMPOSITE_MIN)
    )
    ranked = sorted(pool, key=key, reverse=True)

    remaining_gb = {b.bin_id: b.capacity_gb for b in bins}
    installed: dict[str, list[GameCandidate]] = {b.bin_id: [] for b in bins}
    overflow: list[GameCandidate] = []

    for candidate in ranked:
        for b in bins:
            if remaining_gb[b.bin_id] >= candidate.size_gb:
                installed[b.bin_id].append(candidate)
                remaining_gb[b.bin_id] -= candidate.size_gb
                break
        else:
            overflow.append(candidate)

    return MultiBinFillResult(
        installed_by_bin={bin_id: tuple(games) for bin_id, games in installed.items()},
        overflow=tuple(overflow),
        used_gb_by_bin={b.bin_id: b.capacity_gb - remaining_gb[b.bin_id] for b in bins},
    )
