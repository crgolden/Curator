from __future__ import annotations

import time

from curator.psn.rate_limiter import EXPIRY_MARGIN_SECONDS, RedisRateLimiter
from curator.testing.generated import lowercase_token, new_positive_count, new_short_interval, new_small_count


class FakeRedis:
    def __init__(self) -> None:
        self.members: dict[str, float] = {}
        self.expire_calls: list[tuple[str, int]] = []

    async def zremrangebyscore(self, name: str, min: float, max: float) -> int:
        to_remove = [member for member, score in self.members.items() if min <= score <= max]
        for member in to_remove:
            del self.members[member]
        return len(to_remove)

    async def zcard(self, name: str) -> int:
        return len(self.members)

    async def zrange(self, name: str, start: int, end: int, *, withscores: bool = False) -> list:
        ordered = sorted(self.members.items(), key=lambda item: item[1])
        sliced = ordered[start : end + 1] if end >= 0 else ordered[start:]
        return sliced if withscores else [member for member, _ in sliced]

    async def zadd(self, name: str, mapping: dict[str, float]) -> int:
        self.members.update(mapping)
        return len(mapping)

    async def expire(self, name: str, seconds: int) -> bool:
        self.expire_calls.append((name, seconds))
        return True


async def test_acquire_under_budget_does_not_pause():
    pauses: list[float] = []
    redis = FakeRedis()
    limiter = RedisRateLimiter(
        redis, max_requests=new_small_count(), window_seconds=new_positive_count(), pause=_recorder(pauses)
    )

    await limiter.acquire()

    assert pauses == []
    (admitted_at,) = redis.members.values()
    assert admitted_at <= time.time()


async def test_acquire_over_budget_waits_out_the_oldest_entry():
    pauses: list[float] = []
    redis = FakeRedis()
    now = time.time()
    max_requests = new_small_count()
    seed_age_seconds = new_small_count()
    redis.members = {lowercase_token(): now - seed_age_seconds for _ in range(max_requests)}
    limiter = RedisRateLimiter(
        redis,
        max_requests=max_requests,
        window_seconds=new_short_interval().total_seconds(),
        pause=_recorder(pauses),
    )

    await limiter.acquire()

    (paused_seconds,) = pauses
    assert paused_seconds > 0
    assert len(redis.members) == max_requests + 1


async def test_acquire_prunes_entries_older_than_the_window():
    redis = FakeRedis()
    now = time.time()
    window_seconds = new_short_interval().total_seconds()
    stale_member = lowercase_token()
    redis.members = {stale_member: now - window_seconds - new_positive_count()}
    limiter = RedisRateLimiter(redis, max_requests=new_small_count(), window_seconds=window_seconds)

    await limiter.acquire()

    (remaining_member,) = redis.members
    assert remaining_member != stale_member


async def test_acquire_sets_expiry_on_the_key():
    redis = FakeRedis()
    key, window_seconds = lowercase_token(), new_positive_count()
    limiter = RedisRateLimiter(redis, key=key, max_requests=new_small_count(), window_seconds=window_seconds)

    await limiter.acquire()

    assert redis.expire_calls[-1] == (key, window_seconds + EXPIRY_MARGIN_SECONDS)


def _recorder(pauses: list[float]):
    async def _pause(seconds: float) -> None:
        pauses.append(seconds)

    return _pause
