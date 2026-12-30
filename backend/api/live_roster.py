"""Spectator roster context from recorded Solo/Duo games, without extra Riot calls."""
from collections import Counter, defaultdict
from itertools import permutations
from math import log

from sqlalchemy import text
from utils.cache import cache_get, cache_set

ROLES = ("Top", "Jungle", "Mid", "ADC", "Support")
POSITIONS = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "MID": "Mid",
             "BOTTOM": "ADC", "BOT": "ADC", "ADC": "ADC", "UTILITY": "Support", "SUPPORT": "Support"}


def public_id(player):
    # Streamer mode can replace the Riot ID with just the champion's name.
    name, _, tag = (player.get("riotId") or "").partition("#")
    if not name.strip() or not tag.strip() or player.get("bot"):
        return None
    return player.get("puuid") or None


def role_score(player, role, champions, history):
    explicit = next((POSITIONS[player[k]] for k in ("teamPosition", "individualPosition", "position")
                     if player.get(k) in POSITIONS), None)
    if explicit:
        return 100 if role == explicit else 0
    if 11 in (player.get("spell1Id"), player.get("spell2Id")) and role == "Jungle":
        return 50

    counts = champions.get(str(player.get("championId")), {})
    recent = history.get(public_id(player), [])
    personal = sum(row["role"] == role for row in recent)
    on_champ = sum(row["role"] == role and row["champion"] == player.get("championId") for row in recent)
    return log(1 + counts.get(role, 0)) + .65 * log(1 + personal) + log(1 + on_champ)


def lane_teams(game):
    players = game.get("participants") or []
    teams = [[i for i, p in enumerate(players) if p.get("teamId") == t] for t in (100, 200)]
    if (len(players) != 10 or any(len(team) != 5 for team in teams)
            or game.get("gameQueueConfigId") not in (400, 420, 430, 440, 490, 700)
            or game.get("mapId", 11) != 11):
        return []
    return teams


def assign_roles(game, champions, history):
    players = game.get("participants") or []
    roles = {}
    for team in lane_teams(game):
        scores = {i: {r: role_score(players[i], r, champions, history) for r in ROLES} for i in team}
        # Pick the best whole lineup so flex picks never occupy the same role.
        best = max(permutations(team), key=lambda order: sum(scores[i][r] for i, r in zip(order, ROLES)))
        roles.update(zip(best, ROLES))
    return roles


async def champion_roles(session, redis):
    key = "live:champion-roles"
    counts = await cache_get(redis, key)
    if counts is None:
        counts = defaultdict(Counter)
        rows = await session.execute(text("""
            SELECT p."championId", COALESCE(NULLIF(p."teamPosition", ''), p."individualPosition"), count(*)
            FROM match_participants p JOIN matches m USING ("gameId")
            WHERE m."queueId" = 420 AND m."gameDuration" >= 300
            GROUP BY 1, 2
        """))
        for champ, position, count in rows:
            if position in POSITIONS:
                counts[str(champ)][POSITIONS[position]] += count
        await cache_set(redis, key, counts, ttl=3600)
    return counts


async def player_context(session, ids):
    history, ranks = defaultdict(list), {}
    if ids:
        rows = await session.execute(text("""
            WITH recent AS (
                SELECT p.puuid, p."championId" AS champion, p.win, p.kills, p.deaths, p.assists,
                       COALESCE(NULLIF(p."teamPosition", ''), p."individualPosition") AS position,
                       row_number() OVER (PARTITION BY p.puuid ORDER BY m."gameStartTimestamp" DESC, m."gameId" DESC) AS n
                FROM match_participants p JOIN matches m USING ("gameId")
                WHERE p.puuid = ANY(:ids) AND m."queueId" = 420 AND m."gameDuration" >= 300
            )
            SELECT * FROM recent WHERE n <= 20 ORDER BY n
        """), {"ids": ids})
        for row in rows.mappings():
            history[row["puuid"]].append({**row, "role": POSITIONS.get(row["position"])})
        rows = await session.execute(text("""
            SELECT DISTINCT ON (puuid) puuid, tier, rank, league_points, snapshot_date
            FROM rank_snapshots WHERE puuid = ANY(:ids) AND queue_type = 'RANKED_SOLO_5x5'
            ORDER BY puuid, captured_at DESC, id DESC
        """), {"ids": ids})
        for pid, tier, rank, lp, date in rows:
            ranks[pid] = {"tier": tier, "division": rank, "lp": lp, "date": date.isoformat()}
    return history, ranks


def form(games):
    if not games:
        return None
    return {
        "games": len(games),
        "wins": sum(g["win"] for g in games),
        "kda": round(sum(g["kills"] + g["assists"] for g in games) / max(1, sum(g["deaths"] for g in games)), 2),
    }
