"""Solo/Duo history for interactive profiles, without additional Riot requests."""
from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from utils.cache import cache_get, cache_set

from api.dependencies import DB_SESSION

router = APIRouter()

HISTORY = """
    SELECT p."gameId", p."championId", p.win, p.kills, p.deaths, p.assists,
           coalesce(nullif(p."teamPosition", ''),p."individualPosition") AS "individualPosition",
           m."gameDuration", m."gameStartTimestamp",
           split_part(m."gameVersion", '.', 1) || '.' || split_part(m."gameVersion", '.', 2) AS patch,
           round((p.challenges->>'cs_per_min')::numeric, 2)::float AS cs_per_min,
           p."totalDamageDealtToChampions" AS damage, p."visionScore" AS vision,
           p."goldEarned" AS gold
    FROM match_participants p JOIN matches m USING ("gameId")
    WHERE p.puuid = :player AND m."queueId" = 420
    ORDER BY m."gameStartTimestamp" DESC, p."gameId" DESC
"""

# Group teammates and opponents separately. A player can appear in both lists.
# Only join identities after reducing the data to repeated encounters.
ENCOUNTERS = """
    WITH games AS (
        SELECT p."gameId", p."teamId", p.win, m."gameStartTimestamp", m.riot_match_id
        FROM match_participants p JOIN matches m USING ("gameId")
        WHERE p.puuid = :player AND m."queueId" = 420
    ), shared AS (
        SELECT DISTINCT ON (p.puuid, g."gameId") p.puuid, p."teamId" = g."teamId" AS ally,
               g.win, g."gameId", g."gameStartTimestamp", p."championId", g.riot_match_id
        FROM games g JOIN match_participants p USING ("gameId")
        WHERE p.puuid <> :player AND p.puuid <> ''
        ORDER BY p.puuid, g."gameId", p.id
    ), grouped AS (
        SELECT puuid, ally, count(*) AS games, count(*) FILTER (WHERE win) AS wins,
               (array_agg("gameId" ORDER BY "gameStartTimestamp" DESC, "gameId" DESC))[1] AS latest
        FROM shared GROUP BY puuid, ally HAVING count(*) >= 2
    ), ranked AS (
        SELECT g.*, s."championId" AS champion, s.riot_match_id,
               row_number() OVER (PARTITION BY g.ally
                   ORDER BY g.games DESC, s."gameStartTimestamp" DESC, g.puuid) AS position
        FROM grouped g JOIN shared s ON s.puuid=g.puuid AND s."gameId"=g.latest
    )
    SELECT r.puuid, r.ally, r.games, r.wins, r.latest, r.champion, s.game_name, s.tag_line,
           coalesce(s.region, lower(split_part(r.riot_match_id, '_', 1)), owner.region) AS region
    FROM ranked r LEFT JOIN summoners s ON s.puuid = r.puuid
    LEFT JOIN summoners owner ON owner.puuid = :player
    WHERE r.position <= 10 ORDER BY r.ally DESC, r.position
"""


@router.get("/summoners/{puuid}/profile-history")
async def profile_history(puuid: str, request: Request, session: AsyncSession = DB_SESSION):
    redis = request.app.state.redis
    key = f"profile_history:{puuid}"
    cached = await cache_get(redis, key)
    if cached is not None:
        return cached
    args = {"player": puuid}
    games = [dict(row) for row in (await session.execute(text(HISTORY), args)).mappings()]
    peers = []
    if len(games) > 1:
        peers = [dict(row) for row in (await session.execute(text(ENCOUNTERS), args)).mappings()]
    result = {"games": games, "peers": peers}
    await cache_set(redis, key, result, ttl=300 if games else 30)
    return result
