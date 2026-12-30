"""Post-game coaching observations, always from the requested player's perspective."""
from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from utils.cache import cache_get, cache_set

from api.analytics import ROSTER
from api.dependencies import DB_SESSION

router = APIRouter()

# Assign legacy slots across the entire roster before narrowing to the player.
# A team lead needs ten distinct slots. A role comparison needs one player on
# each side in that role. Never turn absent evidence into a zero.
COACH_SQL = f"""
    WITH games AS (
        SELECT m."gameId", m."gameDuration" duration, m."gameStartTimestamp" started
        FROM matches m JOIN match_participants p USING ("gameId")
        WHERE p.puuid=:player AND m."queueId"=420 AND m."gameDuration">=600
        ORDER BY started DESC, m."gameId" DESC LIMIT 20
    ), numbered AS ({ROSTER}), slots AS (
        SELECT * FROM numbered WHERE "gameId" IN (
            SELECT "gameId" FROM numbered GROUP BY "gameId"
            HAVING count(*)=10 AND count(DISTINCT puuid)=10 AND count(DISTINCT slot)=10
               AND min(slot)=1 AND max(slot)=10
               AND count(*) FILTER (WHERE "teamId"=100)=5
               AND count(*) FILTER (WHERE "teamId"=200)=5
        )
    ), roster AS (
        SELECT s.*, p.kills, p.assists, p.win, p."visionScore" vision,
               (p.challenges->>'dragonTakedowns')::int
               + (p.challenges->>'baronTakedowns')::int
               + (p.challenges->>'riftHeraldTakedowns')::int objectives,
               count(*) OVER (PARTITION BY s."gameId",s."teamId",s.role) role_count,
               sum(p.kills) OVER (PARTITION BY s."gameId",s."teamId") team_kills
        FROM slots s JOIN match_participants p USING ("gameId",puuid)
    ), pairs AS (
        SELECT g.*, me."teamId" team, me.role, me.win, me."championId" champion,
               me.slot mine, other.slot rival, other."championId" opponent,
               me.vision, other.vision rival_vision,
               me.objectives, other.objectives rival_objectives,
               100.0::float*(me.kills+me.assists)/nullif(me.team_kills,0) participation,
               100.0::float*(other.kills+other.assists)/nullif(other.team_kills,0) rival_participation
        FROM games g JOIN roster me USING ("gameId")
        LEFT JOIN roster other ON me."gameId"=other."gameId"
           AND me."teamId"<>other."teamId" AND me.role=other.role
           AND me.role_count=1 AND other.role_count=1
           AND me.role IN ('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')
        WHERE me.puuid=:player
    ), frames AS (
        SELECT DISTINCT ON (f.match_id, f.minute, f.participant_id)
               f.match_id, f.minute, f.participant_id slot, f.total_gold gold,
               f.minions_killed+f.jungle_minions_killed cs
        FROM match_timeline_frames f JOIN games g ON g."gameId"=f.match_id
        WHERE f.minute>=1 AND f.minute*60<=g.duration
          AND abs(extract(epoch FROM f.frame_timestamp) - f.minute*60)<=5
        ORDER BY f.match_id, f.minute, f.participant_id, f.frame_timestamp, f.id
    ), checkpoints AS (
        SELECT f.match_id, f.minute,
               max(f.gold) FILTER (WHERE f.slot=p.mine)
                   - max(f.gold) FILTER (WHERE f.slot=p.rival) AS gold_gap,
               max(f.cs) FILTER (WHERE f.slot=p.mine)
                   - max(f.cs) FILTER (WHERE f.slot=p.rival) AS cs_gap,
               CASE WHEN count(*)=10
                    THEN sum(CASE WHEN s."teamId"=p.team THEN f.gold ELSE -f.gold END)
               END AS lead
        FROM frames f JOIN pairs p ON p."gameId"=f.match_id
        JOIN slots s ON s."gameId"=f.match_id AND s.slot=f.slot
        GROUP BY f.match_id, f.minute
    ), summaries AS (
        SELECT match_id,
               max(gold_gap) FILTER (WHERE minute=15) AS gold15,
               max(cs_gap) FILTER (WHERE minute=15) AS cs15,
               max(cs_gap) FILTER (WHERE minute=20) AS cs20,
               min(minute) FILTER (WHERE lead>=3000 AND minute*60<=g.duration-120) AS lead_minute
        FROM checkpoints JOIN games g ON g."gameId"=match_id
        GROUP BY match_id
    )
    SELECT p."gameId" AS id, p.started, p.duration, p.champion, p.opponent, p.role,
           p.win, p.vision, p.rival_vision, p.participation, p.rival_participation,
           p.objectives, p.rival_objectives, c.gold15, c.cs15, c.cs20, c.lead_minute
    FROM pairs p LEFT JOIN summaries c ON c.match_id=p."gameId"
    ORDER BY p.started DESC, p."gameId" DESC
"""


@router.get("/summoners/{puuid}/coach")
async def coach(puuid: str, request: Request, session: AsyncSession = DB_SESSION):
    """Up to twenty eligible Solo/Duo games. No Riot calls or profile writes."""
    redis = request.app.state.redis
    key = f"coach:{puuid}"
    cached = await cache_get(redis, key)
    if cached is not None:
        return cached
    rows = (await session.execute(text(COACH_SQL), {"player": puuid})).mappings()
    result = {"games": [dict(row) for row in rows]}
    await cache_set(redis, key, result, ttl=300 if result["games"] else 30)
    return result
