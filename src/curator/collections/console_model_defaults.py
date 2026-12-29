from __future__ import annotations

from curator.psn.title_platform import ConsolePlatform

MODEL_CAPACITY_GB: dict[str, float] = {
    "PS5 Digital Edition": 667.0,
    "PS5 Disc Edition": 667.0,
    "PS5 Slim Digital Edition": 842.0,
    "PS5 Slim Disc Edition": 842.0,
    "PS5 Pro": 1750.0,
    "PS4 Original 500GB": 430.0,
    "PS4 Original 1TB": 850.0,
    "PS4 Slim 500GB": 430.0,
    "PS4 Slim 1TB": 850.0,
    "PS4 Pro": 850.0,
}

PLATFORM_FALLBACK_GB: dict[str, float] = {ConsolePlatform.PS5: 667.0, ConsolePlatform.PS4: 430.0}
UNKNOWN_PLATFORM_FALLBACK_GB = 500.0


def default_capacity_gb(platform: str, model: str | None) -> tuple[float, bool]:
    if model is not None and model in MODEL_CAPACITY_GB:
        return MODEL_CAPACITY_GB[model], True
    return PLATFORM_FALLBACK_GB.get(platform, UNKNOWN_PLATFORM_FALLBACK_GB), False
