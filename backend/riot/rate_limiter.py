from __future__ import annotations

import math
from dataclasses import dataclass

from redis.asyncio import Redis

SHORT_LIMIT, LONG_LIMIT = 20, 100
# Background traffic must leave room for interactive calls in both windows.
RESERVE = (4, 15)
PREFIX = "riot:rate-limit"

# Oldest first. Lists retain duplicate timestamps when requests arrive together.
# Redis serializes the two quota checks and writes across processes.
WINDOWS_LUA = """
local t = redis.call('TIME')
local now = t[1] * 1000 + math.floor(t[2] / 1000)
local cost = tonumber(ARGV[5])
local wait = math.max(0, redis.call('PTTL', KEYS[3]))
local remaining = {}
for i=1,2 do
    local limit = tonumber(ARGV[2*i-1])
    local window = tonumber(ARGV[2*i])
    local key = KEYS[i]
    local first = redis.call('LINDEX', key, 0)
    while first and tonumber(first) <= now - window do
        redis.call('LPOP', key)
        first = redis.call('LINDEX', key, 0)
    end
    remaining[i] = limit - redis.call('LLEN', key)
    if remaining[i] < cost then
        local release = redis.call('LINDEX', key, cost - remaining[i] - 1)
        wait = math.max(wait, tonumber(release) + window - now)
    end
end
if wait > 0 then return {0, wait, remaining[1], remaining[2]} end
for i=1,2 do
    for j=1,cost do redis.call('RPUSH', KEYS[i], now) end
    redis.call('PEXPIRE', KEYS[i], ARGV[2*i])
end
return {1, 0, remaining[1]-cost, remaining[2]-cost}
"""

COOLDOWN_LUA = """
if redis.call('PTTL', KEYS[1]) < tonumber(ARGV[1]) then
    redis.call('SET', KEYS[1], 1, 'PX', ARGV[1])
end
return 1
"""


@dataclass(slots=True)
class RateLimitDecision:
    allowed: bool
    retry_after_ms: int
    short_remaining: int
    long_remaining: int


class RiotDualBucketRateLimiter:
    """Atomic rolling windows shared across all platforms using the same API key."""

    def __init__(
        self,
        redis_client: Redis,
        *,
        key_prefix: str = PREFIX,
        short_limit: int = SHORT_LIMIT,
        short_window_seconds: int = 1,
        long_limit: int = LONG_LIMIT,
        long_window_seconds: int = 120,
        background: bool = False,
    ) -> None:
        if short_limit <= 0 or long_limit <= 0:
            raise ValueError("Bucket limits must be positive integers.")
        if short_window_seconds <= 0 or long_window_seconds <= 0:
            raise ValueError("Bucket windows must be positive integers.")

        prefix = key_prefix.rstrip(":") + ":rolling"
        self.keys = [prefix + suffix for suffix in (":short", ":long", ":cooldown")]
        if background:
            short_limit = max(1, short_limit - RESERVE[0])
            long_limit = max(1, long_limit - RESERVE[1])
        self.limits = (short_limit, short_window_seconds * 1000, long_limit, long_window_seconds * 1000)
        self._reserve = redis_client.register_script(WINDOWS_LUA)
        self._cooldown = redis_client.register_script(COOLDOWN_LUA)

    async def cooldown(self, seconds: float) -> None:
        await self._cooldown(keys=[self.keys[2]], args=[max(1, math.ceil(seconds * 1000))])

    async def acquire(self, scope: str = "global", tokens: int = 1) -> RateLimitDecision:
        # Keep the existing scope argument, but never multiply quota by region.
        if not 1 <= tokens <= min(self.limits[0], self.limits[2]):
            raise ValueError("Request cost must fit both windows.")
        result = await self._reserve(keys=self.keys, args=[*self.limits, tokens])
        return RateLimitDecision(bool(result[0]), result[1], result[2], result[3])
