"""Best-effort API caching, with bounded per-player invalidation."""

import asyncio
import json
import logging
from collections import Counter
from typing import Any
from weakref import WeakValueDictionary

import redis as sync
from redis.asyncio import Redis

logger = logging.getLogger(__name__)
PREFIX = "dashboard:v3:"
STATS: Counter[str] = Counter()
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
PROFILE = {
    "summoner",
    "ranked_summary",
    "champion_stats",
    "stats_overview",
    "tilt_prediction",
    "damage_efficiency",
    "vision_impact",
    "matchups",
    "playstyle",
    "perf_scatter",
    "matches",
    "gold_curves",
    "kda_trend",
    "insights",
    "ingestion",
    "profile_history",
    "coach",
}


async def cache_get(redis: Redis, key: str) -> Any | None:
    try:
        raw = await redis.get(PREFIX + key)
        if not key.startswith("operations:"):
            STATS["hit" if raw is not None else "miss"] += 1
        return json.loads(raw) if raw is not None else None
    except (sync.RedisError, ValueError):
        STATS["error"] += 1
        logger.warning("Cache read failed")
        return None


async def cache_set(
    redis: Redis, key: str, value: Any, ttl: int, *, owner: str | None = None
) -> None:
    kind, _, suffix = key.partition(":")
    try:
        async with redis.pipeline() as pipe:
            pipe.setex(PREFIX + key, ttl, json.dumps(value, default=str))
            if owner or kind in PROFILE:
                index = PREFIX + "keys:" + (owner or suffix.split(":")[0])
                pipe.sadd(index, PREFIX + key)
                pipe.expire(index, max(3600, ttl))
            await pipe.execute()
    except sync.RedisError:
        STATS["error"] += 1
        logger.warning("Cache write failed")


async def cached_read(redis, key, ttl, load):
    """Collapse concurrent misses without sharing the request's SQL session."""
    hit = await cache_get(redis, key)
    if hit is not None:
        return hit
    lock = _locks.setdefault(key, asyncio.Lock())
    waiting = lock.locked()
    async with lock:
        if waiting:
            hit = await cache_get(redis, key)
            if hit is not None:
                STATS["joined"] += 1
                return hit
        value = await load()
        await cache_set(redis, key, value, ttl)
        return value


# One pipeline per match. Never scan Redis or touch rate limiter and Celery keys.
_INVALIDATE = """
for _, index in ipairs(KEYS) do
    for _, key in ipairs(redis.call('SMEMBERS', index)) do
        redis.call('UNLINK', key)
    end
    redis.call('DEL', index)
end
return 1
"""


def invalidate_profiles(url: str, players: list[str], game_id: int | None = None) -> None:
    keys = [PREFIX + "keys:" + p for p in set(players) if p]
    try:
        with (
            sync.from_url(url, socket_timeout=2, socket_connect_timeout=2) as client,
            client.pipeline() as pipe,
        ):
            if keys:
                pipe.eval(_INVALIDATE, len(keys), *keys)
            if game_id is not None:
                pipe.delete(
                    *(
                        PREFIX + f"{name}:{game_id}"
                        for name in ("match_gold_diff", "match_detail", "timeline", "review")
                    )
                )
            pipe.execute()
    except sync.RedisError:
        logger.warning("Cache invalidation failed", exc_info=True)
