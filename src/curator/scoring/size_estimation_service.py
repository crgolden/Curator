from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from curator.psn.title_platform import ConsolePlatform

INDIE_TIER: Final = "Indie"


@dataclass(frozen=True, slots=True)
class SizeEstimate:
    estimate_id: str
    title_pattern: str | None
    aaa_tier: str | None
    genre_class: str | None
    platform: ConsolePlatform
    size_gb: float


def estimate_install_size_gb(
    title: str,
    genre: str | None,
    platform: ConsolePlatform,
    aaa_tier: str,
    estimates: list[SizeEstimate],
) -> float | None:
    title_lower = title.lower()

    title_matches = [
        (estimate.title_pattern, estimate)
        for estimate in estimates
        if estimate.title_pattern and estimate.platform == platform and estimate.title_pattern.lower() in title_lower
    ]
    if title_matches:
        return float(_longest_match(title_matches).size_gb)

    genre_lower = genre.lower() if genre is not None else None
    tier_matches = [
        estimate for estimate in estimates if estimate.aaa_tier == aaa_tier and estimate.platform == platform
    ]

    genre_matches = [
        (estimate.genre_class, estimate)
        for estimate in tier_matches
        if genre_lower is not None and estimate.genre_class and estimate.genre_class.lower() in genre_lower
    ]
    if genre_matches:
        return float(_longest_match(genre_matches).size_gb)

    generic_matches = [estimate for estimate in tier_matches if not estimate.genre_class]
    if generic_matches:
        return float(generic_matches[0].size_gb)

    return None


def _longest_match(matches: list[tuple[str, SizeEstimate]]) -> SizeEstimate:
    _, longest = max(matches, key=_pattern_length)
    return longest


def _pattern_length(match: tuple[str, SizeEstimate]) -> int:
    pattern, _ = match
    return len(pattern)
