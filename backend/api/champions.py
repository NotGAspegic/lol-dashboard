"""Solo/Duo tier lists, patch history and champion reports from the stored sample."""
from collections import Counter, defaultdict
from itertools import combinations
from typing import Annotated, Literal

from db.match_events import decode_events
from fastapi import APIRouter, HTTPException, Query, Request
from riot.client import PLATFORM_TO_REGIONAL_CLUSTER
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from utils.cache import cache_get, cached_read
from utils.riot_identity import normalize_region_for_lookup

from api.analytics import LATEST
from api.dependencies import DB_SESSION

router = APIRouter()
Role = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
Tier = Literal["IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD", "DIAMOND",
               "MASTER", "GRANDMASTER", "CHALLENGER"]
Patch = Annotated[str, Query(pattern=r"^[0-9]{1,3}\.[0-9]{1,3}$")]
Region = Annotated[str, Query(max_length=8)]
TTL = 300

# Prefer the immutable match identifier. Older games have no platform in the
# match table. Only infer one when every known player agrees, as in match review.
BASE = """
    SELECT m."gameId", m."gameDuration" AS duration,
           substring(m."gameVersion" from '^([0-9]+[.][0-9]+)') AS patch,
           lower(split_part(m.riot_match_id, '_', 1)) AS platform
    FROM matches m WHERE m."queueId"=420 AND m."gameDuration">=300
"""
REGIONS = """
    SELECT b.*, coalesce(b.platform, inferred) AS region
    FROM base b LEFT JOIN (
        SELECT p."gameId", min(lower(s.region)) AS inferred
        FROM base old JOIN match_participants p USING ("gameId") JOIN summoners s USING (puuid)
        WHERE old.platform IS NULL GROUP BY 1 HAVING count(distinct lower(s.region))=1
    ) legacy USING ("gameId")
"""
# A single most frequent tier is required. Ties and unknown lobbies are excluded.
RANKS = f"""
    ranks AS ({LATEST}), votes AS (
        SELECT p."gameId", r.tier, count(*) AS votes
        FROM match_participants p JOIN ranks r USING (puuid) GROUP BY 1,2
    ), ranked AS (
        SELECT *, rank() OVER (PARTITION BY "gameId" ORDER BY votes DESC) AS place FROM votes
    ), known AS (
        SELECT "gameId", max(tier) AS tier FROM ranked WHERE place=1 GROUP BY 1 HAVING count(*)=1
    ),
"""
ROLE = """coalesce(nullif(p."teamPosition",''),p."individualPosition")"""


def cohort(tier, region, patch=None):
    """Only add costly joins when the corresponding filter is in use."""
    # Compute region and tier membership once. Joining the two estimates directly
    # can make Postgres repeat the entire region aggregate for every ranked game.
    ranked = 'AND "gameId"=ANY(ARRAY(SELECT "gameId" FROM known WHERE tier=:tier))'
    return f"""
        WITH base AS ({BASE}), {RANKS if tier else ''}
        pool AS MATERIALIZED ({REGIONS if region else 'SELECT * FROM base'}),
        games AS MATERIALIZED (
            SELECT "gameId", patch, duration FROM pool
            WHERE true {ranked if tier else ''}
            {'AND region=:region' if region else ''} {'AND patch=:patch' if patch else ''}
        )
    """


def platform(region):
    if region is None:
        return None
    value = normalize_region_for_lookup(region)
    if value not in PLATFORM_TO_REGIONAL_CLUSTER:
        raise HTTPException(422, "Unknown platform")
    return value


def patch_key(value):
    return tuple(map(int, value.split(".")))


async def options(cache, session):
    return await cached_read(cache, "meta:v2:filters", TTL, lambda: _load_options(session))


async def _load_options(session):
    rows = (await session.execute(text(f"""
        WITH base AS ({BASE}), servers AS ({REGIONS})
        SELECT patch, region, count(*) AS games,
               count(*) FILTER (WHERE platform IS NULL AND region IS NOT NULL) AS estimated
        FROM servers GROUP BY 1,2
    """))).mappings().all()
    return {
        "patches": sorted({r["patch"] for r in rows if r["patch"]}, key=patch_key, reverse=True),
        "regions": sorted({r["region"] for r in rows if r["region"] in PLATFORM_TO_REGIONAL_CLUSTER}),
        "estimated": sum(r["estimated"] for r in rows),
        "total": sum(r["games"] for r in rows),
    }


def rating(wins: int, games: int) -> float:
    return (wins + 20) / (games + 40) * 100


def grade(wins, games):
    if games < 10:
        return None
    score = rating(wins, games)
    return next(label for cutoff, label in ((56, "S+"), (54, "S"), (51, "A"), (49, "B"),
                                             (46, "C"), (0, "D")) if score >= cutoff)


def sample(wins, games):
    return {"games": games, "wins": wins, "winrate": round(100 * wins / games, 1)}


SUMMARY = f"""
    , totals AS (SELECT patch, count(*) AS matches FROM games GROUP BY patch)
    SELECT g.patch, t.matches, p."championId" AS champion, count(*) AS games, sum(p.win::int) AS wins,
           count(distinct p."gameId") AS picks, sum(p.kills+p.assists) AS takedowns,
           sum(p.deaths) AS deaths, sum(p."totalDamageDealtToChampions") AS damage,
           sum(p."goldEarned") AS gold, sum(g.duration) AS seconds
    FROM games g JOIN match_participants p USING ("gameId")
    JOIN totals t ON t.patch IS NOT DISTINCT FROM g.patch
    WHERE (CAST(:role AS text) IS NULL OR {ROLE}=:role) AND p."championId">0
    GROUP BY 1,2,3
"""


def standings(rows, filters, patch):
    # All rows report the same match denominator for a given patch.
    sizes = {r["patch"]: r["matches"] for r in rows}
    by_champ = defaultdict(dict)
    for row in rows:
        by_champ[row["champion"]][row["patch"]] = row
    patches = [v for v in filters["patches"] if not patch or patch_key(v) <= patch_key(patch)]
    total = sizes.get(patch, 0) if patch else sum(sizes.values())
    result = {"matches": total, "filters": filters, "trend_patches": patches[:10][::-1], "rows": []}
    for champion, records in by_champ.items():
        if patch and patch not in records:
            continue
        selected = [records[patch]] if patch else records.values()
        sums = {field: sum(r[field] for r in selected)
                for field in ("wins", "games", "picks", "takedowns", "deaths", "gold", "damage", "seconds")}
        wins, n = sums["wins"], sums["games"]
        history = []
        for v in result["trend_patches"]:
            r = records.get(v)
            history.append(sample(r["wins"], r["games"]) if r else None)
        change = None
        if len(history) >= 2 and all(point and point["games"] >= 10 for point in history[-2:]):
            a, b = history[-2:]
            change = round(100 * (b["wins"]/b["games"] - a["wins"]/a["games"]), 1)
        result["rows"].append({
            "champion": champion, **sample(wins, n), "score": rating(wins, n), "grade": grade(wins, n),
            "kda": round(sums["takedowns"]/max(1, sums["deaths"]), 2),
            "pickrate": round(100*sums["picks"]/total, 2), "history": history, "change": change,
            "dpm": round(sums["damage"]*60/sums["seconds"]), "gpm": round(sums["gold"]*60/sums["seconds"]),
        })
    result["rows"].sort(key=lambda r: (r["grade"] is None, -r["score"], -r["games"], r["champion"]))
    return result


@router.get("/champions")
async def champions(request: Request, role: Role | None = None, tier: Tier | None = None,
                    patch: Patch | None = None, region: Region | None = None,
                    session: AsyncSession = DB_SESSION):
    region = platform(region)
    cache = request.app.state.redis
    key = f"meta:v2:{tier}:{role}:{region}"

    async def aggregate():
        return [dict(r) for r in (await session.execute(text(cohort(tier, region) + SUMMARY),
                                                    {"role": role, "tier": tier, "region": region})).mappings()]

    async def render():
        rows = await cached_read(cache, key, TTL, aggregate)
        return standings(rows, await options(cache, session), patch)

    # Avoid loading thousands of per-patch aggregates on repeated page views.
    return await cached_read(cache, f"{key}:view:{patch}", 90, render)


DETAIL = f"""
    , relevant AS (
        SELECT g."gameId" FROM games g JOIN match_participants p USING ("gameId")
        WHERE p."championId"=:champion AND (CAST(:role AS text) IS NULL OR {ROLE}=:role)
    ), roster AS (
        SELECT p.id, p."gameId", p."championId" AS champion, p."teamId" AS team, {ROLE} AS role,
               coalesce(p.riot_slot,row_number() OVER (PARTITION BY p."gameId" ORDER BY p.id)) AS slot
        FROM match_participants p WHERE p."gameId" IN (SELECT "gameId" FROM relevant)
    ), pairs AS (
        SELECT a.id, a.slot, a.role,
               array_agg(DISTINCT b.champion) FILTER (WHERE a.team=b.team AND b.id<>a.id) AS allies,
               CASE WHEN a.role IN ('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')
                      AND count(*) FILTER (WHERE b.team=a.team AND b.role=a.role)=1
                      AND count(*) FILTER (WHERE b.team<>a.team AND b.role=a.role)=1
                    THEN min(b.champion) FILTER (WHERE b.team<>a.team AND b.role=a.role) END AS opponent,
               count(*) FILTER (WHERE b.slot=a.slot)=1 AND count(*)=10 AS valid_slot
        FROM roster a JOIN roster b USING ("gameId")
        WHERE a.champion=:champion AND (CAST(:role AS text) IS NULL OR a.role=:role)
        GROUP BY 1,2,3
    )
    SELECT pairs.*, p.win, p.perks, p.items, CASE WHEN valid_slot THEN m.review_events END AS events,
           CASE WHEN valid_slot AND m.riot_match_id IS NOT NULL AND m.review_events IS NULL
                  AND p.items IS NOT NULL THEN m."gameId" END AS loadable,
           m."gameStartTimestamp" AS started
    FROM pairs JOIN match_participants p USING (id) JOIN matches m USING ("gameId")
    WHERE CAST(:opponent AS int) IS NULL OR pairs.opponent=:opponent
"""


def orders(events, slot, build):
    """Replay the shop log in order. Never sort item slots into a purchase path."""
    purchases, sold, skills = [], [], ()
    for e in events:
        if e["actor"] != slot:
            continue
        if e["kind"] == "skills":
            skills = tuple(e["order"][:9])
        if e["kind"] != "item":
            continue
        item = e["item"]
        if e["action"] == "Bought":
            purchases.append(item)
        elif e["action"] == "Undo sale":
            if sold and sold[-1][1] == item:
                index, _ = sold.pop()
                purchases.insert(index, item)
        elif e["action"] in ("Undo", "Sold") and item in purchases:
            index = len(purchases) - 1 - purchases[::-1].index(item)
            purchases.pop(index)
            if e["action"] == "Sold":
                sold.append((index, item))
    # Work backwards to match the final copies when components were consumed.
    retained = Counter(build)
    path = []
    for item in reversed(purchases):
        if retained[item] > 0:
            path.append(item)
            retained[item] -= 1
    return tuple(path[::-1][:3]), skills


def recommendations(rows):
    groups = ("opponents", "synergies", "roles", "runes", "builds", "items", "orders", "skills", "pairs")
    counts = {name: Counter() for name in groups}
    wins = {name: Counter() for name in groups}
    coverage = Counter(games=0, builds=0, runes=0, orders=0, skills=0)
    latest = None
    for row in rows:
        def add(group, key, won=row["win"]):
            counts[group][key] += 1
            wins[group][key] += int(won)

        if row["opponent"]:
            add("opponents", row["opponent"])
        for ally in set(row.get("allies") or []):
            if ally:
                add("synergies", ally)
        if row.get("role"):
            add("roles", row["role"])
        if row.get("loadable"):
            candidate = (row["started"], row["loadable"])
            if latest is None or candidate > latest:
                latest = candidate
        coverage["games"] += 1
        styles = (row["perks"] or {}).get("styles", [])
        runes = tuple(s["perk"] for style in styles for s in style.get("selections", []) if s.get("perk"))
        if runes:
            add("runes", runes)
            coverage["runes"] += 1
        build = tuple(sorted(i for i in (row["items"] or [])[:6] if i))
        if build:
            coverage["builds"] += 1
            add("builds", build)
            for item in set(build):
                add("items", item)
            for pair in combinations(sorted(set(build)), 2):
                add("pairs", pair)
        if row.get("events"):
            path, skills = orders(decode_events(row["events"]), row["slot"], build)
            for group, order in (("skills", skills), ("orders", path)):
                if order:
                    coverage[group] += 1
                    add(group, order)
    output = {"coverage": dict(coverage), "loadable": latest[1] if latest else None}
    for group, samples in counts.items():
        results = [{"id": key, **sample(wins[group][key], n)} for key, n in samples.items()]
        results.sort(key=lambda r: (-r["games"], r["id"]))
        if group == "pairs":
            # Item prices are in the client's Data Dragon catalog. Send only
            # repeated combinations and let the display filter by cost.
            results = [r for r in results if r["games"] >= 3]
        elif group not in ("opponents", "synergies", "roles"):
            supported = [r for r in results if r["games"] >= 3]
            results = sorted(supported, key=lambda r: -rating(r["wins"], r["games"]))[:5] or results[:3]
        output[group] = results
    return output


@router.get("/champions/{champion_id}")
async def champion_detail(champion_id: int, request: Request, role: Role | None = None,
                          tier: Tier | None = None, patch: Patch | None = None,
                          region: Region | None = None, opponent: Annotated[int, Query(gt=0)] | None = None,
                          session: AsyncSession = DB_SESSION):
    region = platform(region)
    cache = request.app.state.redis
    revision = await cache_get(cache, f"champion-events:{champion_id}")
    key = f"champion:v4:{champion_id}:{tier}:{role}:{region}:{patch}:{opponent}:{revision}"
    async def load():
        params = {"champion": champion_id, "role": role, "tier": tier, "region": region, "patch": patch, "opponent": opponent}
        rows = (await session.execute(text(cohort(tier, region, patch) + DETAIL), params)).mappings()
        return recommendations(rows)

    return await cached_read(cache, key, TTL, load)
