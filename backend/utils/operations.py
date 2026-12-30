"""Short-lived operational telemetry. No account IDs or credentials in reports."""

import json
import logging
import time
from functools import lru_cache

from config import settings
from redis import Redis, RedisError

OPS = "farsight:ops:v1:"
QUEUES = ("priority_ingestion", "refresh", "ingestion")
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def connection():
    return Redis.from_url(
        settings.redis_url, decode_responses=True, socket_timeout=1, socket_connect_timeout=1
    )


def report(name, **values):
    """Use one expiring record per producer, including when a process exits."""
    try:
        connection().setex(OPS + name, 86400, json.dumps({"at": int(time.time()), **values}))
    except RedisError:
        logger.warning("Could not publish %s status", name)


def sample_size(client, used, now):
    # Keep one sample per hour. History stays outside the database being measured.
    hour = int(now // 3600)
    with client.pipeline() as pipe:
        pipe.hset(OPS + "storage", hour % 168, f"{hour}:{used}")
        pipe.expire(OPS + "storage", 8 * 86400)
        pipe.execute()


def count_task(name, state, result):
    if not name.startswith("worker.tasks."):
        return
    now = int(time.time())
    bucket = OPS + f"activity:{now // 3600}"
    try:
        with connection().pipeline() as pipe:
            pipe.hincrby(bucket, state.lower(), 1)
            if isinstance(result, dict):
                if result.get("inserted") is True:
                    pipe.hincrby(bucket, "matches", 1)
                if result.get("ranked_snapshots_updated"):
                    pipe.hincrby(bucket, "profiles", 1)
                if result.get("reason") == "storage_cutoff":
                    pipe.hincrby(bucket, "blocked", 1)
            pipe.expire(bucket, 90000)
            pipe.execute()
    except RedisError:
        logger.warning("Could not record worker activity")


def player_task(name, args, task_id, *, done):
    # Replace the synchronous, cluster-wide inspect broadcasts on profile views.
    if (
        not args
        or not isinstance(args[0], str)
        or name.rsplit(".", 1)[-1]
        not in {"refresh_summoner", "ingest_summoner_matches", "snapshot_summoner_rank"}
    ):
        return
    key = OPS + "pending:" + args[0]
    try:
        with connection().pipeline() as pipe:
            if done:
                pipe.zrem(key, task_id)
            else:
                pipe.zadd(key, {task_id: int(time.time()) + 900})
                pipe.expire(key, 900)
            pipe.delete("dashboard:v3:ingestion:" + args[0])
            pipe.execute()
    except RedisError:
        logger.warning("Could not record player task")
