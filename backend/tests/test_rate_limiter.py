import asyncio
import shutil
import subprocess
import time

import pytest
from redis.asyncio import Redis
from riot.rate_limiter import RiotDualBucketRateLimiter


@pytest.mark.skipif(not shutil.which("redis-server"), reason="requires Redis server")
def test_shared_rolling_windows(tmp_path):
    socket = tmp_path / "test.sock"
    server = subprocess.Popen([
        "redis-server", "--port", "0", "--unixsocket", str(socket),
        "--dir", str(tmp_path), "--save", "",
    ])

    async def verify():
        async with Redis(unix_socket_path=str(socket)) as redis:
            clients = [RiotDualBucketRateLimiter(redis) for _ in range(3)]
            regions = ["na1", "kr", "euw1"]
            results = await asyncio.gather(*[
                clients[i % 3].acquire(regions[i % 3]) for i in range(30)
            ])
            assert sum(r.allowed for r in results) == 20
            assert (await clients[0].acquire()).retry_after_ms > 0
            await asyncio.sleep(1.05)
            assert (await clients[1].acquire()).long_remaining == 79

            # Preload an older burst still inside the rolling two-minute window.
            sec, usec = await redis.time()
            now = sec * 1000 + usec // 1000
            await redis.lpush(clients[0].keys[1], *([now - 90000] * 79))
            denied = await clients[2].acquire("kr")
            assert not denied.allowed and 28000 < denied.retry_after_ms <= 30000
            await clients[0].cooldown(60)
            await clients[1].cooldown(1)
            assert (await clients[2].acquire()).retry_after_ms > 58000

            foreground = RiotDualBucketRateLimiter(redis, key_prefix="priority")
            background = RiotDualBucketRateLimiter(redis, key_prefix="priority", background=True)
            assert (await background.acquire("kr", tokens=16)).allowed
            assert not (await background.acquire("euw1")).allowed
            assert (await foreground.acquire("na1", tokens=4)).allowed
            assert not (await foreground.acquire("kr")).allowed
            await redis.lpush(foreground.keys[1], *([now - 60000] * 65))
            await asyncio.sleep(1.05)
            assert not (await background.acquire()).allowed
            assert (await foreground.acquire(tokens=15)).allowed
            assert not (await foreground.acquire()).allowed
            await background.cooldown(20)
            assert (await foreground.acquire()).retry_after_ms >= 19000

    try:
        for _ in range(100):
            if socket.exists():
                break
            time.sleep(.02)
        asyncio.run(verify())
    finally:
        server.terminate()
        server.wait(timeout=5)
