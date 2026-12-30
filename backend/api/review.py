"""Post-game analysis. Read paths never call Riot."""
import asyncio
from itertools import pairwise

import httpx
from config import settings
from database_sync import DEFAULT_IMPORT_LIMIT_MB
from db.match_events import decode_events, encode_events, summarize_events, with_fights
from fastapi import APIRouter, HTTPException, Request
from models.db import Match
from redis.exceptions import RedisError
from riot.client import (
    PLATFORM_TO_REGIONAL_CLUSTER,
    RiotAPIError,
    RiotClient,
    RiotMatchNotFoundError,
)
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from utils.cache import PREFIX, cache_get, cache_set
from utils.riot_identity import normalize_region_for_lookup

from api.analytics import LATEST, gold_diff, timeline
from api.dependencies import DB_SESSION

router = APIRouter()
ROLES = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
METRICS = """
    coalesce(nullif(p."teamPosition",''), p."individualPosition") AS role,
    r.tier, ln(1.0 + (p.kills+p.assists)::float/greatest(p.deaths,1)) AS combat,
    (p.kills+p.assists)::float/greatest(1,sum(p.kills) OVER
        (PARTITION BY p."gameId",p."teamId")) AS involvement,
    p."totalDamageDealtToChampions"*60.0::float/nullif(m."gameDuration",0) AS damage,
    p."goldEarned"*60.0::float/nullif(m."gameDuration",0) AS income,
    p."visionScore"*60.0::float/nullif(m."gameDuration",0) AS vision
"""
FROM = """
    FROM match_participants p JOIN matches m USING ("gameId")
    LEFT JOIN ranks r ON r.puuid=p.puuid
"""
ROSTER_SQL = f"""
    WITH ranks AS ({LATEST})
    SELECT p.puuid, p."championId" champion, p."teamId" team, p.win, s.region,
           coalesce(p.riot_slot,row_number() OVER (ORDER BY p.id)) AS slot, {METRICS}
    {FROM} LEFT JOIN summoners s ON s.puuid=p.puuid
    WHERE p."gameId"=:game ORDER BY slot
"""
WEIGHTS = {"combat": 30, "involvement": 20, "damage": 20, "income": 20, "vision": 10}
SUPPORT = {"combat": 25, "involvement": 25, "damage": 10, "income": 10, "vision": 30}
AGGREGATES = ", ".join(f"avg({k}) AS {k}, stddev_pop({k}) AS {k}_sd" for k in WEIGHTS)
BASELINES = f"""
    WITH ranks AS ({LATEST}), samples AS (
        SELECT {METRICS} {FROM} WHERE m."queueId"=420 AND m."gameDuration">=600
    )
    SELECT role, tier, count(*) games, {AGGREGATES}
    FROM samples WHERE involvement IS NOT NULL
    GROUP BY GROUPING SETS ((role, tier), (role))
    HAVING (grouping(tier)=1 OR tier IS NOT NULL) AND count(*)>=30
"""


def grade_players(roster, baselines):
    groups = {(row["role"], row["tier"]): row for row in baselines}
    grades = {}
    for p in roster:
        role = p["role"]
        ref = groups.get((role, p["tier"])) or groups.get((role, None))
        if not ref or role not in ROLES or any(p[k] is None for k in WEIGHTS):
            continue
        weights = SUPPORT if role == "UTILITY" else WEIGHTS
        z = 0
        for k, weight in weights.items():
            sd = ref[k + "_sd"]
            if sd:
                z += weight / 100 * max(-2.5, min(2.5, (p[k] - ref[k]) / sd))
        score = round(max(0, min(100, 60 + 22 * z)), 1)
        grade = next(g for floor, g in [(92, "S+"), (82, "S"), (70, "A"), (55, "B"),
                                          (40, "C"), (0, "D")] if score >= floor)
        grades[p["puuid"]] = {"score": score, "grade": grade, "tier": ref["tier"],
                                  "sample": ref["games"], "role": role, "badge": None}
    for won, badge in [(True, "MVP"), (False, "ACE")]:
        side = [p for p in roster if p["win"] == won]
        if len(side) == 5 and all(p["puuid"] in grades for p in side):
            best = max(side, key=lambda p: (grades[p["puuid"]]["score"], -p["slot"]))
            grades[best["puuid"]]["badge"] = badge
    return grades


def lanes(roster, frames):
    by_minute = {frame["minute"]: frame["stats"] for frame in frames}
    pairs = []
    for role in ROLES:
        sides = [[p for p in roster if p["role"] == role and p["team"] == side] for side in (100, 200)]
        if any(len(side) != 1 for side in sides):
            continue
        blue, red = (side[0] for side in sides)
        points = []
        for minute in (10, 15, 20):
            stats = by_minute.get(minute, {})
            a, b = stats.get(str(blue["slot"])), stats.get(str(red["slot"]))
            if a and b:
                points.append({"minute": minute, "gold": a["total_gold"]-b["total_gold"],
                                   "cs": a["cs"]-b["cs"], "xp": a["xp"]-b["xp"]})
        pairs.append({"role": role, "blue": blue["slot"], "red": red["slot"], "points": points})
    return pairs


async def checkpoints(session, game_id, duration, snapshots):
    # The gold curve deliberately keeps the *last* frame of each minute. In games
    # ending at 15:xx, for example, the 15m comparison needs the first one instead.
    final = duration // 60
    frames = snapshots["frames"]
    if final not in (10, 15, 20):
        return frames
    rows = (await session.execute(text("""
        SELECT DISTINCT ON (participant_id) participant_id, total_gold, xp,
               minions_killed + jungle_minions_killed AS cs
        FROM match_timeline_frames
        WHERE match_id=:game AND minute=:minute
          AND extract(epoch FROM frame_timestamp) <= :checkpoint
        ORDER BY participant_id, frame_timestamp, id
    """), {"game": game_id, "minute": final, "checkpoint": final*60 + 5})).mappings()
    stats = {str(r["participant_id"]): r for r in rows}
    return [f for f in frames if f["minute"] != final] + [{"minute": final, "stats": stats}]


def swings(curve):
    """Strongest separated one-minute moves. Do not compare across data gaps."""
    candidates = []
    for a, b in pairwise(curve):
        if b["minute"] != a["minute"] + 1:
            continue
        before, after = a["gold_diff"], b["gold_diff"]
        change = after - before
        if abs(change) >= 500:
            candidates.append({"minute": b["minute"], "before": before, "after": after,
                                   "change": change, "reversal": before*after < 0})
    chosen = []
    for point in sorted(candidates, key=lambda s: abs(s["change"]), reverse=True):
        if all(abs(point["minute"]-other["minute"]) >= 2 for other in chosen):
            chosen.append(point)
        if len(chosen) == 3:
            break
    return sorted(chosen, key=lambda s: s["minute"])


async def load_game(session, game_id):
    game = (await session.execute(select(Match.riot_match_id, Match.gameDuration,
                                         Match.queueId, Match.review_events)
                                  .where(Match.gameId == game_id))).one_or_none()
    if not game:
        raise HTTPException(404, "Match not found.")
    roster = (await session.execute(text(ROSTER_SQL), {"game": game_id})).mappings().all()
    return game, roster


def riot_id(game, roster, game_id):
    if game.riot_match_id:
        return game.riot_match_id
    regions = {normalize_region_for_lookup(p["region"]) for p in roster if p["region"]}
    if len(regions) == 1 and next(iter(regions)) in PLATFORM_TO_REGIONAL_CLUSTER:
        return f"{next(iter(regions)).upper()}_{game_id}"
    return None


def event_rows(events, roster):
    return with_fights(events, {p["slot"]: p["team"] for p in roster})


@router.get("/matches/{game_id}/review")
async def review(game_id: int, request: Request, session: AsyncSession = DB_SESSION):
    redis = request.app.state.redis
    key = f"review:{game_id}"
    hit = await cache_get(redis, key)
    if hit is not None:
        return hit
    game, roster = await load_game(session, game_id)
    snapshots = await timeline(session, game_id, redis)
    complete = len(roster) == len(snapshots["players"]) == 10
    curve = gold_diff(snapshots) if complete else []
    grades = {}
    if game.queueId == 420 and game.gameDuration >= 600:
        refs = await cache_get(redis, "grade-baselines:v1")
        if refs is None:
            refs = [dict(row) for row in (await session.execute(text(BASELINES))).mappings()]
            await cache_set(redis, "grade-baselines:v1", refs, ttl=3600)
        grades = grade_players(roster, refs)
    result = {
        "grades": grades, "swings": swings(curve), "curve": curve,
        "players": [{k: p[k] for k in ("slot", "puuid", "team", "role", "champion")} for p in roster],
        "lanes": lanes(roster, await checkpoints(session, game_id, game.gameDuration, snapshots)),
        "events": event_rows(decode_events(game.review_events), roster),
        "can_load": bool(riot_id(game, roster, game_id) and len(roster) == 10),
    }
    await cache_set(redis, key, result, ttl=600)
    return result


def validated_events(payload, match_id, roster):
    meta = payload.get("metadata") or {}
    slots = {p["slot"]: p["puuid"] for p in roster}
    # Metadata is unordered. The participantId in info binds each event to its player.
    players = (payload.get("info") or {}).get("participants") or []
    reported = {p.get("participantId"): p.get("puuid") for p in players if isinstance(p, dict)}
    if (meta.get("matchId") != match_id or set(slots) != set(range(1, 11))
            or len(players) != 10 or slots != reported
            or set(meta.get("participants") or []) != set(slots.values())):
        raise HTTPException(409, "Riot’s match ID or roster does not match this game.")
    events = summarize_events(payload)
    if events is None:
        raise HTTPException(422, "Riot returned an incomplete timeline.")
    return events


@router.post("/matches/{game_id}/events")
async def load_events(game_id: int, request: Request, session: AsyncSession = DB_SESSION):
    redis = request.app.state.redis
    game, roster = await load_game(session, game_id)
    if game.review_events is not None:
        return event_rows(decode_events(game.review_events), roster)
    match_id = riot_id(game, roster, game_id)
    if not match_id or len(roster) != 10:
        raise HTTPException(409, "Missing a reliable platform or complete roster.")
    size = await session.scalar(text("SELECT pg_database_size(current_database())"))
    if size >= DEFAULT_IMPORT_LIMIT_MB * 1_000_000:
        raise HTTPException(507, "The database has reached the import limit.")
    await session.rollback()
    try:
        if not await redis.set(PREFIX + f"event-load:{game_id}", "1", nx=True, ex=60):
            raise HTTPException(429, "This timeline was requested recently. Try again in a minute.")
        async with asyncio.timeout(18), RiotClient(
            settings.riot_api_key.get_secret_value(), redis_url=settings.redis_url
        ) as client:
            payload = await client.get_timeline(match_id, match_id.split("_")[0].lower())
    except RiotMatchNotFoundError:
        raise HTTPException(404, "Riot no longer has this timeline.") from None
    except (TimeoutError, RiotAPIError, RedisError, httpx.HTTPError, ValueError):
        raise HTTPException(503, "Timeline unavailable. Check the Riot key and try again later.") from None
    events = validated_events(payload, match_id, roster)
    await session.execute(update(Match).where(Match.gameId == game_id, Match.review_events.is_(None))
                          .values(review_events=encode_events(events)))
    await session.commit()
    try:
        async with redis.pipeline() as pipe:
            pipe.delete(PREFIX + f"review:{game_id}")
            # Retire all filter variants of the affected champion reports.
            for player in roster:
                pipe.setex(PREFIX + f"champion-events:{player['champion']}", 600, str(game_id))
            await pipe.execute()
    except RedisError:
        pass  # The committed event log is still available after the review cache expires.
    return event_rows(events, roster)
