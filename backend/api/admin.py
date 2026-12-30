"""Private, read-only operations snapshots. No external API requests."""

import asyncio
import json
import math
import os
import secrets
import time
from collections import Counter, deque
from pathlib import Path

from config import settings
from database import AsyncSessionFactory
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from riot.rate_limiter import LONG_LIMIT, RESERVE, SHORT_LIMIT
from riot.rate_limiter import PREFIX as LIMIT_PREFIX
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from utils.cache import STATS, cached_read
from utils.operations import OPS, QUEUES

router = APIRouter()
PRIVATE = {"Cache-Control": "private, no-store", "Vary": "Authorization", "X-Robots-Tag": "noindex"}
RECENT: deque[tuple[float, int]] = deque(maxlen=500)


def admin_token():
    if settings.farsight_admin_token:
        return settings.farsight_admin_token.get_secret_value()
    # Explicitly opted in by the WSL launcher. Never fall back to a
    # development credential on production or staging.
    filename = os.getenv("FARSIGHT_LOCAL_ADMIN_FILE")
    if filename and settings.environment == "development":
        try:
            path = Path(filename)
            if not path.stat().st_mode & 0o077:
                return path.read_text().strip()
        except OSError:
            pass
    return ""


async def require_admin(request: Request):
    token = admin_token()
    if len(token) < 32 or not token.isascii():
        raise HTTPException(404, "Not found", headers=PRIVATE)
    auth = request.headers.getlist("authorization")
    if len(auth) != 1 or not secrets.compare_digest(auth[0].encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Access denied", headers={**PRIVATE, "WWW-Authenticate": "Bearer"})


def performance():
    recent = list(RECENT)
    durations = sorted(duration for duration, _ in recent)
    return {
        "requests": len(recent),
        "errors": sum(status >= 500 for _, status in recent),
        "p95_ms": round(durations[math.ceil(len(recent) * 0.95) - 1], 1) if recent else None,
        "cache": {name: STATS[name] for name in ("hit", "miss", "error", "joined")},
    }


DATABASE = """
    SELECT pg_database_size(current_database()) AS bytes,
           (SELECT count(*) FROM matches) AS matches,
           (SELECT max("gameStartTimestamp") FROM matches) AS latest,
           (SELECT count(*) FROM failed_ingestions) AS failed,
           count(*) AS players,
           count(*) FILTER (WHERE last_updated < now() - make_interval(hours => :hours)) AS due
    FROM summoners
"""
TABLES = """
    SELECT relname AS name, pg_total_relation_size(relid) AS bytes,
           pg_indexes_size(relid) AS indexes
    FROM pg_stat_user_tables WHERE schemaname = current_schema()
      AND relname IN ('matches', 'summoners', 'match_participants', 'match_timeline_frames',
                      'rank_snapshots', 'failed_ingestions')
    ORDER BY bytes DESC
"""


async def database_stats(redis):
    async with AsyncSessionFactory() as session:
        start = time.perf_counter()
        await session.execute(text("SELECT 1"))
        latency = round(1000 * (time.perf_counter() - start), 1)

        async def load():
            data = (
                (await session.execute(text(DATABASE), {"hours": settings.auto_refresh_hours}))
                .mappings()
                .one()
            )
            rows = (await session.execute(text(TABLES))).mappings()
            return {**data, "tables": [dict(row) for row in rows], "at": int(time.time())}

        if redis is not None:
            data = await cached_read(
                redis, f"operations:db:{settings.auto_refresh_hours}", 45, load
            )
        else:
            data = await load()
        return {**data, "ping_ms": latency}


def activity(buckets, hour):
    history, totals = [], Counter()
    for i, raw in enumerate(buckets):
        row = {
            k: int(raw.get(k, 0))
            for k in ("success", "failure", "retry", "matches", "profiles", "blocked")
        }
        totals.update(row)
        history.append({"at": (hour - 23 + i) * 3600, **row})
    return {"totals": dict(totals), "hourly": history}


def usage(times, now_ms, window, limit, reserve):
    used = sum(int(t) > now_ms - window for t in times)
    return {"used": used, "limit": limit, "reserve": reserve}


async def redis_stats(redis):
    start = time.perf_counter()
    if not await redis.ping():
        raise RedisError("No ping")
    ping = round(1000 * (time.perf_counter() - start), 1)
    hour = int(time.time() // 3600)
    prefix = LIMIT_PREFIX + ":rolling:"
    async with redis.pipeline(transaction=False) as pipe:
        pipe.time()
        pipe.lrange(prefix + "short", 0, SHORT_LIMIT - 1)
        pipe.lrange(prefix + "long", 0, LONG_LIMIT - 1)
        pipe.pttl(prefix + "cooldown")
        pipe.ttl(OPS + "riot-denied")
        pipe.hvals(OPS + "storage")
        for key in ("collector", "scheduler", "interactive", "background"):
            pipe.get(OPS + key)
        for key in QUEUES:
            pipe.llen(key)
        for i in range(hour - 23, hour + 1):
            pipe.hgetall(OPS + f"activity:{i}")
        stamp, short, long, delay, denied, storage, *rest = await pipe.execute()
    now = stamp[0] * 1000 + stamp[1] // 1000
    collector, scheduler, interactive, background = (json.loads(v) if v else None for v in rest[:4])
    samples = (value.split(":") for value in storage)
    history = sorted(
        (
            {"at": int(h) * 3600, "bytes": int(size)}
            for h, size in samples
            if hour - 168 < int(h) <= hour
        ),
        key=lambda point: point["at"],
    )
    return {
        "ping_ms": ping,
        "queues": dict(zip(QUEUES, rest[4:7])),
        "collector": collector,
        "scheduler": scheduler,
        "interactive": interactive,
        "background": background,
        "short": usage(short, now, 1000, SHORT_LIMIT, RESERVE[0]),
        "long": usage(long, now, 120000, LONG_LIMIT, RESERVE[1]),
        "cooldown": max(0, math.ceil(delay / 1000)),
        "denied": max(0, denied),
        "storage": history,
        **activity(rest[7:], hour),
    }


@router.get("/admin/overview", dependencies=[Depends(require_admin)], include_in_schema=False)
async def overview(request: Request):
    redis = request.app.state.redis
    try:
        async with asyncio.timeout(2):
            workers = await redis_stats(redis)
    except (TimeoutError, RedisError, OSError, ValueError):
        workers = None
    try:
        async with asyncio.timeout(6):
            database = await database_stats(redis if workers else None)
    except (TimeoutError, SQLAlchemyError, OSError):
        database = None
    return JSONResponse(
        content={
            "at": int(time.time()),
            "database": database,
            "redis": workers,
            "api": performance(),
            "limit_mb": settings.import_limit_mb,
            "schedule": {
                "enabled": settings.auto_refresh_enabled,
                "hours": settings.auto_refresh_hours,
                "batch": settings.auto_refresh_batch,
            },
        },
        headers=PRIVATE,
    )
