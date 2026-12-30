"""Solo/Duo analytics from observed games. Never infer unobserved purchases or ranks."""
import asyncio

import httpx
from config import settings
from fastapi import APIRouter, HTTPException, Request
from models.db import Match, Summoner
from riot.client import RiotClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from utils.cache import cache_get, cache_set

from api.dependencies import DB_SESSION

router = APIRouter()
LATEST = """
    SELECT DISTINCT ON (puuid) puuid, tier FROM rank_snapshots
    WHERE queue_type = 'RANKED_SOLO_5x5' ORDER BY puuid, captured_at DESC, id DESC
"""
# Historical imports stored the entire roster in Riot order. Number BEFORE filtering.
ROSTER = """
    SELECT p."gameId", p.puuid, p."teamId", p."championId",
           coalesce(nullif(p."teamPosition", ''), p."individualPosition") AS role,
           coalesce(p.riot_slot, row_number() OVER (PARTITION BY p."gameId" ORDER BY p.id)) AS slot
    FROM match_participants p JOIN games USING ("gameId")
"""
# The last partial minute can include a second snapshot. Count each slot once.
FRAMES = """
    SELECT DISTINCT ON (f.match_id, f.minute, f.participant_id)
           f.match_id, f.minute, f.total_gold, f.xp, f.level,
           f.minions_killed + f.jungle_minions_killed AS cs,
           r.slot, r."teamId" AS team, r."championId" AS champion, r.puuid, r.role
    FROM roster r JOIN match_timeline_frames f
      ON f.match_id = r."gameId" AND f.participant_id = r.slot
    ORDER BY f.match_id, f.minute, f.participant_id, f.frame_timestamp DESC, f.id DESC
"""


async def timeline(session, game_id: int, redis):
    key = f"timeline:{game_id}"
    hit = await cache_get(redis, key)
    if hit is not None:
        return hit
    rows = (await session.execute(text(f"""
        WITH games AS (SELECT "gameId" FROM matches WHERE "gameId"=:id),
        roster AS ({ROSTER}), frames AS ({FRAMES})
        SELECT * FROM frames ORDER BY minute, slot
    """), {"id": game_id})).mappings().all()
    if not rows and await session.get(Match, game_id) is None:
        raise HTTPException(404, "match not found")
    minutes: dict[int, dict] = {}
    players = {}
    for row in rows:
        slot = row["slot"]
        players[slot] = {k: row[k] for k in ("slot", "team", "champion", "puuid", "role")}
        minute = minutes.setdefault(row["minute"], {"minute": row["minute"], "stats": {}})
        minute["stats"][str(slot)] = {k: row[k] for k in ("total_gold", "xp", "level", "cs")}
    result = {"players": list(players.values()), "frames": list(minutes.values())}
    await cache_set(redis, key, result, ttl=3600)
    return result


def gold_diff(data):
    result = []
    for frame in data["frames"]:
        stats = frame["stats"]
        totals = {100: 0, 200: 0}
        if len(stats) != len(data["players"]):
            continue
        for p in data["players"]:
            totals[p["team"]] += stats[str(p["slot"])]["total_gold"]
        result.append({"minute": frame["minute"], "blue_gold": totals[100], "red_gold": totals[200],
                       "gold_diff": totals[100] - totals[200]})
    return result


@router.get("/matches/{game_id}/timeline")
async def get_timeline(game_id: int, request: Request, session: AsyncSession = DB_SESSION):
    return await timeline(session, game_id, request.app.state.redis)


@router.get("/summoners/{puuid}/mastery")
async def mastery(puuid: str, request: Request, session: AsyncSession = DB_SESSION):
    cache = request.app.state.redis
    key = f"mastery:{puuid}"
    hit = await cache_get(cache, key)
    if hit is not None:
        return hit
    region = await session.scalar(select(Summoner.region).where(Summoner.puuid == puuid))
    if not region:
        raise HTTPException(404, "summoner not found")
    await session.rollback()  # release the connection while waiting for Riot
    try:
        async with asyncio.timeout(8), RiotClient(
            settings.riot_api_key.get_secret_value(), redis_url=settings.redis_url
        ) as client:
            rows = await client.get_masteries(puuid, region)
        result = {"available": True, "champions": [
            {"champion": int(r["championId"]), "level": int(r["championLevel"]),
             "points": int(r["championPoints"])} for r in rows
        ]}
    except (TimeoutError, httpx.HTTPError, KeyError, ValueError, TypeError):
        result = {"available": False, "champions": []}
    await cache_set(cache, key, result, ttl=3600 if result["available"] else 60)
    return result


PHASE_SQL = f"""
    WITH games AS (
        SELECT m."gameId", m."gameDuration" AS duration
        FROM matches m JOIN match_participants p USING ("gameId")
        WHERE p.puuid=:player AND m."queueId"=420 AND m."gameDuration">=300
        ORDER BY m."gameStartTimestamp" DESC, m."gameId" DESC LIMIT 20
    ), roster AS ({ROSTER}), frames AS ({FRAMES}),
    gaps AS (
        SELECT a.match_id, a.minute, g.duration,
               a.total_gold-b.total_gold AS gap
        FROM frames a JOIN frames b USING (match_id, minute, role)
        JOIN games g ON g."gameId"=a.match_id
        WHERE a.puuid=:player AND b.team<>a.team
          AND a.role IN ('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')
          AND a.minute IN (0,14,25,g.duration/60)
    ), changes AS (
        SELECT a.match_id, a.minute, b.gap-a.gap AS gain,
               least(coalesce(s.finish,a.duration),a.duration)-a.minute*60 AS seconds
        FROM gaps a JOIN (VALUES (0,840),(14,1500),(25,NULL)) s(start_min,finish)
          ON a.minute=s.start_min
        JOIN gaps b ON a.match_id=b.match_id AND b.minute=least(coalesce(s.finish,a.duration),a.duration)/60
        WHERE b.minute>a.minute
    )
    SELECT minute, count(*) AS games, round(sum(gain)*60.0/sum(seconds),1)::float AS lead_per_min
    FROM changes GROUP BY minute ORDER BY minute
"""
COMPARE_SQL = f"""
    WITH ranks AS ({LATEST}), main AS (
        SELECT coalesce(nullif(p."teamPosition",''),p."individualPosition") role
        FROM match_participants p JOIN matches m USING ("gameId")
        WHERE p.puuid=:player AND m."queueId"=420 AND m."gameDuration">=300
        GROUP BY 1 ORDER BY count(*) DESC, 1 LIMIT 1
    ), cohort AS (
        SELECT p.puuid=:player AS personal, main.role, r.tier, p.puuid, p.win,
               p.kills, p.deaths, p.assists, p."goldEarned", p."visionScore",
               m."gameDuration", (p.challenges->>'cs_per_min')::float AS cs,
               (p.challenges->>'kill_participation')::float AS kp
        FROM main CROSS JOIN match_participants p JOIN matches m USING ("gameId")
        LEFT JOIN ranks r ON r.puuid=p.puuid
        WHERE (p.puuid=:player OR r.tier=(SELECT tier FROM ranks WHERE puuid=:player))
          AND m."queueId"=420 AND m."gameDuration">=300
          AND coalesce(nullif(p."teamPosition",''),p."individualPosition")=main.role
    )
    SELECT personal, role, tier, count(*) AS games, count(distinct puuid) AS players,
           sum(kills+assists)::float/greatest(sum(deaths),1) AS kda,
           avg(cs) AS cs, avg(kp)*100 AS participation,
           sum("goldEarned")*60.0::float/sum("gameDuration") AS gold,
           sum("visionScore")*60.0::float/sum("gameDuration") AS vision,
           avg(win::int)::float*100 AS wins
    FROM cohort GROUP BY personal, role, tier
"""


@router.get("/summoners/{puuid}/insights")
async def insights(puuid: str, request: Request, session: AsyncSession = DB_SESSION):
    cache = request.app.state.redis
    key = f"insights:{puuid}"
    hit = await cache_get(cache, key)
    if hit is not None:
        return hit
    params = {"player": puuid}
    rows = await session.execute(text(COMPARE_SQL), params)
    result: dict[str, object] = {"self": None, "peers": None}
    for row in rows.mappings():
        result["self" if row["personal"] else "peers"] = dict(row)
    result["phases"] = [dict(r) for r in (await session.execute(text(PHASE_SQL), params)).mappings()]
    await cache_set(cache, key, result, ttl=300)
    return result
