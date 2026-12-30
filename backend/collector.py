"""Discover ranked players and wait for each Celery import before sending more."""
import argparse
import asyncio
import random
import signal
import threading
import time
from pathlib import Path

import httpx
from celery.exceptions import CeleryError
from celery.exceptions import TimeoutError as TaskTimeout
from config import settings
from database_sync import DEFAULT_IMPORT_LIMIT_MB, SyncSessionFactory, database_size_bytes
from kombu.exceptions import KombuError
from models.db import Summoner
from redis.exceptions import RedisError
from riot.client import PLATFORM_TO_REGIONAL_CLUSTER, RiotAPIError, RiotClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from utils.operations import report
from worker.celery_app import celery_app

TIERS = ["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND"]
ALIASES = {"na": "na1", "euw": "euw1", "eune": "eun1", "br": "br1", "jp": "jp1"}
CONTROL = Path(".venv/farsight/collector.paused")


def options(argv=None):
    parser = argparse.ArgumentParser(
        prog="scripts/collector.sh start",
        description="Run until stopped. Controls: pause, resume, status, logs, stop.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--regions", default="na,euw,kr", help="comma-separated platforms")
    parser.add_argument("--tiers", default=",".join(TIERS), help="comma-separated tiers")
    parser.add_argument("--games", type=int, default=5, help="recent Solo/Duo games per player (1-20)")
    parser.add_argument("--minutes", type=int, default=0, help="optional minutes between rounds (0 for continuous)")
    parser.add_argument("--max-mb", type=int, default=DEFAULT_IMPORT_LIMIT_MB, help="stop before next player at this database size")
    parser.add_argument("--rounds", type=int, default=0, help="round limit, 0 runs continuously")
    parser.add_argument("--validate", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    regions = [v.strip().lower() for v in args.regions.split(",")]
    args.regions = list(dict.fromkeys(ALIASES.get(r, r) for r in regions))
    args.tiers = [v.strip().upper() for v in args.tiers.split(",")]
    if not set(args.regions) <= PLATFORM_TO_REGIONAL_CLUSTER.keys():
        parser.error("Use a platform like na, euw, kr or " + ", ".join(PLATFORM_TO_REGIONAL_CLUSTER))
    if not set(args.tiers) <= set(TIERS):
        parser.error("Choose from " + ", ".join(TIERS))
    if not 1 <= args.games <= 20 or args.minutes < 0 or args.max_mb < 1 or args.rounds < 0:
        parser.error("Invalid game count, interval, storage threshold or round limit")
    return args


async def discover(region, tier):
    async with RiotClient(settings.riot_api_key.get_secret_value(), redis_url=settings.redis_url, background=True) as client:
        candidates = await client.ranked_candidates(
            region, tier, random.choice(["I", "II", "III", "IV"]), random.randint(1, 5)
        )
    return candidates


def choose_new(candidates):
    with SyncSessionFactory() as db:
        known = set(db.scalars(select(Summoner.puuid).where(Summoner.puuid.in_(candidates))))
    fresh = sorted(set(candidates) - known)
    return random.choice(fresh) if fresh else None


def import_player(puuid, region, games):
    job = celery_app.send_task(
        "worker.tasks.refresh.refresh_summoner", args=[puuid, region],
        kwargs={"count": games, "queue": 420}, queue="ingestion", expires=300,
    )
    profile = job.get(timeout=600)
    if not profile.get("dispatched"):
        return None
    batch = celery_app.AsyncResult(profile["fanout_task_id"]).get(timeout=600)
    inserted = 0
    for task in batch.get("dispatched_tasks", []):
        result = celery_app.AsyncResult(task["task_id"]).get(timeout=600)
        inserted += int(result["inserted"])
    with SyncSessionFactory() as db:
        player = db.get(Summoner, puuid)
        return f"{player.game_name}#{player.tag_line}", inserted


def wait_if_paused():
    while CONTROL.read_text().strip() == "pause":
        time.sleep(2)


def run(args, progress=None):
    if progress is None:
        progress = {}
    print(f"Regions {args.regions}, tiers {args.tiers}, {args.games} games/player, "
          f"{args.minutes} min rest, stop at {args.max_mb} MB, rounds={args.rounds or 'continuous'}")
    players = games = cycle = failures = 0
    while not args.rounds or cycle < args.rounds:
        for index, region in enumerate(args.regions):
            wait_if_paused()
            tier = args.tiers[(cycle + index) % len(args.tiers)]
            progress.update(region=region, tier=tier, phase="discovering")
            try:
                with SyncSessionFactory() as db:
                    size = database_size_bytes(db)
                if size >= args.max_mb * 1_000_000:
                    raise SystemExit(f"Storage threshold reached ({size / 1e6:.1f} MB). Collection stopped.")
                print(f"Round {cycle+1}: {region} {tier}, database {size / 1e6:.1f} MB")
                candidates = asyncio.run(asyncio.wait_for(discover(region, tier), timeout=180))
                puuid = choose_new(candidates)
                if not puuid:
                    print("No new players on sampled page")
                    continue
                wait_if_paused()
                progress.update(phase="importing")
                result = import_player(puuid, region, args.games)
                failures = 0
                if result:
                    name, added = result
                    games += added
                    players += 1
                    progress.update(players=players, games=games)
                    print(f"{region} {name}: +{added} games | session: {players} players, {games} games")
                else:
                    print(f"{region}: player no longer available")
            except TaskTimeout:
                raise SystemExit("Worker timed out. Check Celery before restarting.")
            except (
                httpx.HTTPError, RiotAPIError, CeleryError, KombuError,
                RedisError, SQLAlchemyError, OSError, ValueError,
            ) as exc:
                progress.update(errors=progress.get("errors", 0) + 1, phase="retrying")
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403):
                    raise SystemExit("Riot denied access. Check the key and restart workers and collector.")
                failures += 1
                print(f"{region}: {type(exc).__name__} (failure {failures}). Check backend logs.")
                if failures >= 3:
                    raise SystemExit("Stopped after three consecutive failures.")
                time.sleep(60)
        cycle += 1
        if args.minutes and (not args.rounds or cycle < args.rounds):
            progress.update(phase="resting")
            print(f"Resting for {args.minutes} minutes")
            time.sleep(args.minutes * 60)


def monitored(args):
    progress = {"phase": "starting", "players": 0, "games": 0, "errors": 0,
                "started": int(time.time()), "limit_mb": args.max_mb}
    stopped = threading.Event()

    def publish():
        while not stopped.is_set():
            state = progress.copy()
            if CONTROL.exists() and CONTROL.read_text().strip() == "pause":
                state["phase"] = "paused"
            report("collector", **state)
            stopped.wait(15)

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    thread = threading.Thread(target=publish, daemon=True)
    thread.start()
    try:
        run(args, progress)
    finally:
        stopped.set()
        thread.join(timeout=3)
        report("collector", **{**progress, "phase": "stopped"})


if __name__ == "__main__":
    config = options()
    if not config.validate:
        monitored(config)
