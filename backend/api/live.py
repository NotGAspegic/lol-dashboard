"""Short-lived, read-only Spectator lookups for tracked players."""
import asyncio
import logging
import time

import httpx
from config import settings
from database import AsyncSessionFactory
from fastapi import APIRouter, HTTPException, Request
from models.db import Summoner
from redis.exceptions import LockError, RedisError
from riot.client import RiotClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from utils.cache import PREFIX, cache_get, cache_set

from api.dependencies import DB_SESSION
from api.live_roster import (
    assign_roles,
    champion_roles,
    form,
    lane_teams,
    player_context,
    public_id,
)

router = APIRouter()
CACHE_SECONDS = 15
FOREGROUND_SECONDS = 2
_pending: dict[str, asyncio.Task] = {}


def game_summary(game: dict, puuid: str, now: int, *, champions=None, history=None, ranks=None) -> dict:
    """Only return public roster fields. Never forward observer credentials."""
    if game.get("gameType") == "CUSTOM_GAME":
        return {"status": "private"}
    players = []
    roles = assign_roles(game, champions or {}, history or {})
    for index, participant in enumerate(game.get("participants") or []):
        pid = public_id(participant)
        perks = participant.get("perks") or {}
        spells = [participant.get(key) for key in ("spell1Id", "spell2Id")]
        runes = perks.get("perkIds") or []
        players.append({
            "team": int(participant.get("teamId") or 0),
            "champion": int(participant.get("championId") or 0),
            "name": participant["riotId"] if pid else None,
            "subject": pid == puuid,
            "profile": pid,
            "role": roles.get(index),
            "spells": [spell for spell in spells if spell],
            "keystone": runes[0] if runes else None,
            "secondary": perks.get("perkSubStyle") or None,
            "rank": (ranks or {}).get(pid),
            "form": form((history or {}).get(pid)),
        })
    start = int(game.get("gameStartTime") or 0)
    seconds = (now - start) // 1000 if start > 0 else int(game.get("gameLength") or 0)
    return {
        "status": "live",
        "game_id": str(game["gameId"]),
        "queue": game.get("gameQueueConfigId"),
        "mode": game.get("gameMode"),
        "elapsed": seconds if seconds > 0 else None,
        "players": players,
        "bans": [{"team": b.get("teamId"), "champion": b["championId"]}
                 for b in game.get("bannedChampions") or [] if (b.get("championId") or 0) > 0],
    }


async def enrich_game(game, puuid, now, region, session, redis):
    if game.get("gameType") == "CUSTOM_GAME" or not game.get("participants"):
        return game_summary(game, puuid, now)

    profiles = {}
    for player in game["participants"]:
        pid = public_id(player)
        if pid:
            name, _, tag = player["riotId"].partition("#")
            profiles[pid] = {
                "puuid": pid, "id": None, "region": region, "preview": True,
                "source": puuid,
                "game_name": name.strip(), "tag_line": tag.strip() or None,
                "profileIconId": player.get("profileIconId") or 0, "summonerLevel": 0,
            }
    # Temporary identity cards let untracked players open without starting imports.
    await asyncio.gather(*(cache_set(redis, f"live-profile:{pid}", profile, ttl=7200)
                           for pid, profile in profiles.items()))
    try:
        async with asyncio.timeout(4):
            champions = await champion_roles(session, redis) if lane_teams(game) else {}
            history, ranks = await player_context(session, list(profiles))
    except (TimeoutError, SQLAlchemyError):
        logging.getLogger(__name__).warning("Live game history unavailable", exc_info=True)
        return game_summary(game, puuid, now)
    return game_summary(game, puuid, now, champions=champions, history=history, ranks=ranks)


def checking():
    return {"status": "checking", "checked_at": time.time_ns() // 1_000_000}


async def fetch_game(redis, key, puuid, region):
    try:
        # Keep a single waiter across API processes, even during a full quota window.
        async with redis.lock(PREFIX + "lock:" + key, timeout=150, blocking=False):
            cached = await cache_get(redis, key)
            if cached is not None:
                return cached
            try:
                async with asyncio.timeout(135), RiotClient(
                    settings.riot_api_key.get_secret_value(), redis_url=settings.redis_url
                ) as client:
                    game = await client.get_active_game(puuid, region)
                now = time.time_ns() // 1_000_000
                result = {"status": "idle"}
                if game is not None:
                    async with AsyncSessionFactory() as session:
                        result = await enrich_game(game, puuid, now, region, session, redis)
            except (TimeoutError, httpx.HTTPError, ValueError, TypeError, KeyError):
                result = {"status": "unavailable"}
                now = time.time_ns() // 1_000_000
            result["checked_at"] = now
            await cache_set(redis, key, result, ttl=CACHE_SECONDS)
            return result
    except LockError:
        return checking()
    except RedisError:
        # Never bypass the shared Riot limiter when Redis is down.
        return {**checking(), "status": "unavailable"}


def completed(task):
    _pending.pop(task.get_name(), None)
    if not task.cancelled() and task.exception():
        logging.getLogger(__name__).error("Live lookup failed", exc_info=task.exception())


@router.get("/summoners/{puuid}/live-game")
async def live_game(puuid: str, request: Request, session: AsyncSession = DB_SESSION):
    redis = request.app.state.redis
    key = f"live-game:{puuid}"
    cached = await cache_get(redis, key)
    if cached is not None and cached["status"] in ("live", "private"):
        return cached

    # A Spectator 404 does not prove someone is offline. A different profile
    # may have since received a public roster containing this exact player.
    preview = await cache_get(redis, f"live-profile:{puuid}")
    source = preview.get("source") if preview else None
    if source and source != puuid:
        shared = await cache_get(redis, f"live-game:{source}")
        if (shared and shared["status"] == "live"
                and (cached is None or shared["checked_at"] > cached["checked_at"])
                and any(p["profile"] == puuid for p in shared["players"])):
            return {**shared, "players": [
                {**p, "subject": p["profile"] == puuid} for p in shared["players"]
            ]}
    if cached is not None:
        return cached
    if key in _pending:
        return checking()

    region = preview.get("region") if preview else None
    if not region:
        region = await session.scalar(select(Summoner.region).where(Summoner.puuid == puuid))
    if not region:
        raise HTTPException(404, "summoner not found")
    await session.rollback()  # do not occupy a DB connection while waiting on Riot

    # A slow check survives short HTTP timeouts. Polls reuse it without spending quota.
    if key in _pending:
        return checking()
    task = asyncio.create_task(fetch_game(redis, key, puuid, region), name=key)
    _pending[key] = task
    task.add_done_callback(completed)
    done, _ = await asyncio.wait({task}, timeout=FOREGROUND_SECONDS)
    return task.result() if done else checking()
