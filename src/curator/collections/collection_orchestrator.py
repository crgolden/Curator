from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from curator.collections.capacity_fill_strategy import MultiBinFillResult, StorageBin, fill_capacity_multi_bin
from curator.collections.collection_spec import CAPACITY_FILL_KIND, CollectionSpec
from curator.collections.filter_list_strategy import apply_filter_list, filter_candidates
from curator.collections.game_candidate import GameCandidate, SizeSource
from curator.collections.repository import CollectionsRepository, RawCandidateRow, StorageDeviceKind, UserConsole
from curator.psn.title_platform import ConsolePlatform
from curator.scoring.scoring_service import composite_score, rank_score
from curator.scoring.size_estimation_service import INDIE_TIER, SizeEstimate, estimate_install_size_gb

_DEFAULT_SIZE_GB: Final = 20.0

BYTES_PER_GB: Final = 1_000_000_000
IGNORED_FILTER_MIN_PERCENT_COMPLETED: Final = "min_percent_completed"
IGNORED_FILTER_REASON_NO_TROPHY_DATA: Final = "no_trophy_data"

CONSOLE_REQUIRED_MESSAGE: Final = "capacity_fill requires a console_id"
UNKNOWN_CONSOLE_MESSAGE: Final = "Unknown console_id {!r} for this user"
UNKNOWN_EXCLUDED_CONSOLES_MESSAGE: Final = "Unknown console_id(s) for this user in exclude_installed_on: {!r}"


@dataclass(frozen=True, slots=True)
class IgnoredFilter:
    filter: str
    reason: str


@dataclass(frozen=True, slots=True)
class CollectionResult:
    included: tuple[GameCandidate, ...]
    excluded: tuple[GameCandidate, ...]
    used_gb: float | None
    unmatched: tuple[GameCandidate, ...] = ()
    ignored_filters: tuple[IgnoredFilter, ...] = ()
    excluded_for_missing_trophy_data: int = 0


class CollectionOrchestrator:
    def __init__(self, repository: CollectionsRepository) -> None:
        self._repository = repository

    async def generate(
        self,
        identity_sub: str,
        spec: CollectionSpec,
        *,
        size_estimates: list[SizeEstimate],
        completion_map: dict[str, int] | None = None,
        completion_available: bool = False,
        chained_candidate_ids: Sequence[str] | None = None,
    ) -> CollectionResult:
        platform: ConsolePlatform | None = None
        bins: list[StorageBin] = []
        routing_genres: tuple[str, ...] = ()

        consoles = None
        if spec.kind == CAPACITY_FILL_KIND or spec.exclude_installed_on:
            consoles = await self._repository.list_user_consoles(identity_sub)

        if spec.exclude_installed_on:
            assert consoles is not None
            _require_owned_consoles(spec.exclude_installed_on, consoles)

        if spec.kind == CAPACITY_FILL_KIND:
            platform, routing_genres, bins = await self._capacity_target(identity_sub, spec, consoles)

        include_non_games = spec.kind == CAPACITY_FILL_KIND
        raw_rows = await self._repository.list_candidates(
            identity_sub,
            platform=platform,
            include_inactive=spec.include_inactive,
            min_percent_completed=spec.min_percent_completed,
            exclude_installed_on=spec.exclude_installed_on,
            include_non_games=include_non_games,
        )
        ignored_filters, excluded_for_missing_trophy_data = await self._completion_floor(
            identity_sub, spec, platform=platform, include_non_games=include_non_games
        )
        media_ceiling_gb = (
            (await self._repository.list_platform_media_ceilings()).get(platform) if platform is not None else None
        )
        completion_map = completion_map or {}
        candidates = [
            self._score(
                row,
                size_estimates,
                platform=platform,
                media_ceiling_gb=media_ceiling_gb,
                percent_completed=completion_map.get(row.game_id, row.percent_completed),
            )
            for row in raw_rows
        ]

        if spec.kind == CAPACITY_FILL_KIND:
            matched = filter_candidates(candidates, spec, completion_available=completion_available)
            fill_result, unmatched = _pack(
                candidates, matched, chained_candidate_ids, bins, routing_genres=routing_genres, spec=spec
            )
            included = tuple(
                candidate for storage_bin in bins for candidate in fill_result.installed_by_bin[storage_bin.bin_id]
            )
            used_gb = sum(fill_result.used_gb_by_bin.values())
            return CollectionResult(
                included=included,
                excluded=fill_result.overflow,
                used_gb=used_gb,
                unmatched=unmatched,
                ignored_filters=ignored_filters,
                excluded_for_missing_trophy_data=excluded_for_missing_trophy_data,
            )

        filtered = apply_filter_list(candidates, spec, completion_available=completion_available)
        included_ids = {candidate.game_id for candidate in filtered}
        excluded = tuple(candidate for candidate in candidates if candidate.game_id not in included_ids)
        return CollectionResult(
            included=tuple(filtered),
            excluded=excluded,
            used_gb=None,
            ignored_filters=ignored_filters,
            excluded_for_missing_trophy_data=excluded_for_missing_trophy_data,
        )

    async def _capacity_target(
        self, identity_sub: str, spec: CollectionSpec, consoles: Sequence[UserConsole] | None
    ) -> tuple[ConsolePlatform, tuple[str, ...], list[StorageBin]]:
        if spec.console_id is None:
            raise ValueError(CONSOLE_REQUIRED_MESSAGE)
        assert consoles is not None
        console = next((c for c in consoles if c.console_id == spec.console_id), None)
        if console is None:
            raise ValueError(UNKNOWN_CONSOLE_MESSAGE.format(spec.console_id))
        platform = console.platform

        bins = [StorageBin(bin_id=console.console_id, capacity_gb=console.effective_capacity_gb)]
        attached_devices = [
            device
            for device in await self._repository.list_storage_devices(identity_sub)
            if device.console_id == spec.console_id
            and (platform != ConsolePlatform.PS5 or device.kind != StorageDeviceKind.USB)
        ]
        bins.extend(
            StorageBin(bin_id=device.device_id, capacity_gb=device.effective_capacity_gb) for device in attached_devices
        )
        return platform, console.routing_genres, bins

    async def _completion_floor(
        self,
        identity_sub: str,
        spec: CollectionSpec,
        *,
        platform: ConsolePlatform | None,
        include_non_games: bool,
    ) -> tuple[tuple[IgnoredFilter, ...], int]:
        if spec.min_percent_completed is None:
            return (), 0
        if await self._repository.user_has_trophy_data(identity_sub):
            excluded_for_missing_trophy_data = await self._repository.count_candidates_missing_trophy_data(
                identity_sub,
                platform=platform,
                include_inactive=spec.include_inactive,
                exclude_installed_on=spec.exclude_installed_on,
                include_non_games=include_non_games,
            )
            return (), excluded_for_missing_trophy_data
        return (IgnoredFilter(IGNORED_FILTER_MIN_PERCENT_COMPLETED, IGNORED_FILTER_REASON_NO_TROPHY_DATA),), 0

    @staticmethod
    def _score(
        row: RawCandidateRow,
        size_estimates: list[SizeEstimate],
        *,
        platform: ConsolePlatform | None,
        media_ceiling_gb: float | None = None,
        percent_completed: int | None = None,
    ) -> GameCandidate:
        comp = composite_score(row.critical_score, row.oc_score, row.psn_rating)
        points = rank_score(comp, row.franchise, is_free_to_play=row.is_free_to_play)
        size_gb, size_source = CollectionOrchestrator._resolve_size(
            row, size_estimates, platform=platform, media_ceiling_gb=media_ceiling_gb
        )
        return GameCandidate(
            game_id=row.game_id,
            title=row.title,
            genre=row.genre,
            aaa_tier=row.aaa_tier,
            franchise=row.franchise,
            composite_score=comp,
            rank_score=points,
            size_gb=size_gb,
            percent_completed=percent_completed,
            size_source=size_source,
        )

    @staticmethod
    def _resolve_size(
        row: RawCandidateRow,
        size_estimates: list[SizeEstimate],
        *,
        platform: ConsolePlatform | None,
        media_ceiling_gb: float | None = None,
    ) -> tuple[float, SizeSource]:
        if row.measured_size_gb is not None:
            return float(row.measured_size_gb), SizeSource.MEASURED

        if row.download_size_bytes is not None:
            return row.download_size_bytes / BYTES_PER_GB, SizeSource.DOWNLOAD

        estimated_gb = estimate_install_size_gb(
            row.title,
            row.genre,
            platform or ConsolePlatform.PS4,
            row.aaa_tier or INDIE_TIER,
            size_estimates,
        )
        if estimated_gb is not None:
            return float(estimated_gb), SizeSource.ESTIMATED

        if platform is not None and media_ceiling_gb is not None and media_ceiling_gb < _DEFAULT_SIZE_GB:
            return media_ceiling_gb, SizeSource.CAPPED_DEFAULT

        return _DEFAULT_SIZE_GB, SizeSource.DEFAULT


def _require_owned_consoles(console_ids: Sequence[str], consoles: Sequence[UserConsole]) -> None:
    owned_console_ids = {console.console_id for console in consoles}
    unknown = [cid for cid in console_ids if cid not in owned_console_ids]
    if unknown:
        raise ValueError(UNKNOWN_EXCLUDED_CONSOLES_MESSAGE.format(unknown))


def _pack(
    candidates: list[GameCandidate],
    matched: list[GameCandidate],
    chained_candidate_ids: Sequence[str] | None,
    bins: list[StorageBin],
    *,
    routing_genres: tuple[str, ...],
    spec: CollectionSpec,
) -> tuple[MultiBinFillResult, tuple[GameCandidate, ...]]:
    matched_ids = {candidate.game_id for candidate in matched}
    by_id = {candidate.game_id: candidate for candidate in candidates}
    chained_ids_set = frozenset(chained_candidate_ids) if chained_candidate_ids else frozenset()
    chained: list[GameCandidate] = []
    seen_chained_ids: set[str] = set()
    for game_id in chained_candidate_ids or ():
        if game_id in matched_ids or game_id in seen_chained_ids:
            continue
        candidate = by_id.get(game_id)
        if candidate is not None:
            chained.append(candidate)
            seen_chained_ids.add(game_id)
    unmatched = tuple(
        candidate
        for candidate in candidates
        if candidate.game_id not in matched_ids and candidate.game_id not in chained_ids_set
    )
    fill_result = fill_capacity_multi_bin(
        matched + chained, bins, routing_genres=routing_genres, sort_order=spec.sort_order
    )
    return fill_result, unmatched
