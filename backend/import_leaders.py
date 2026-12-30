"""One-shot Riot Solo/Duo leaderboard import. Run from backend with python -m import_leaders."""
import argparse
import asyncio
import json
from pathlib import Path

import httpx
from config import settings
from database_sync import DEFAULT_IMPORT_LIMIT_MB, SyncSessionFactory, database_size_bytes
from db.match_identity import canonical_id
from db.ops_sync import upsert_rank_snapshots_sync, upsert_summoner_sync
from models.db import Match, Summoner
from models.riot_dtos import LeagueEntryDTO
from redis.asyncio import Redis
from riot.client import PLATFORM_TO_REGIONAL_CLUSTER, RiotClient, platform_base_url
from sqlalchemy import select, text, update
from utils.cache import PREFIX
from worker.celery_app import celery_app

PLATFORMS = [p for p in PLATFORM_TO_REGIONAL_CLUSTER if p not in {"ph2", "th2"}]
QUEUE = "RANKED_SOLO_5x5"
STATE = Path(".venv/farsight/leaders.json")
LIMIT = DEFAULT_IMPORT_LIMIT_MB * 1_000_000


def top_entries(entries):
    unique = {row["puuid"]: row for row in entries if row.get("puuid")}
    leaders = sorted(unique.values(), key=lambda row: (-row["leaguePoints"], -row["wins"], row["puuid"]))
    if len(leaders) < 20:
        raise ValueError("Incomplete Challenger roster")
    return leaders[:20]


def save(state):
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps(state))
    temp.replace(STATE)


def size():
    with SyncSessionFactory() as db:
        return database_size_bytes(db)


def check_space():
    used = size()
    if used >= LIMIT:
        raise SystemExit(f"Storage cutoff reached: {used / 1e6:.2f} MB")


async def ladder(client, platform):
    url = f"{platform_base_url(platform)}/lol/league/v4/challengerleagues/by-queue/{QUEUE}"
    response = await client._get_with_rate_limit(url=url, region=platform)
    response.raise_for_status()
    data = response.json()
    if data["queue"] != QUEUE or data["tier"] != "CHALLENGER":
        raise ValueError("Unexpected ladder")
    return top_entries(data["entries"])


async def profile(client, platform, entry):
    puuid = entry["puuid"]
    dto = await client.get_summoner_by_puuid(puuid, platform)
    account = await client.get_account_by_puuid(puuid, platform)
    if dto.puuid != puuid or account.puuid != puuid or not account.gameName or not account.tagLine:
        raise ValueError("Invalid Riot identity")
    dto.gameName, dto.tagLine = account.gameName, account.tagLine
    rank = LeagueEntryDTO.model_validate({**entry, "tier": "CHALLENGER", "queueType": QUEUE})
    with SyncSessionFactory.begin() as db:
        upsert_summoner_sync(db, dto, platform)
        upsert_rank_snapshots_sync(db, puuid, [rank])
    entry["saved"] = True


async def attempt(fn, *args):
    for retry in range(3):
        try:
            return await fn(*args)
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (401, 403):
                raise SystemExit(f"Riot denied access ({code}). Check API key and resume.")
            if retry == 2 or code < 500:
                print(fn.__name__, args[1], "HTTP", code)
                return None
        except (httpx.TransportError, ValueError, KeyError) as exc:
            if retry == 2:
                print(fn.__name__, args[1], type(exc).__name__)
                return None
        await asyncio.sleep(2 ** retry)


async def profiles(client, state):
    for platform in PLATFORMS:
        if platform not in state:
            rows = await attempt(ladder, client, platform)
            if rows:
                state[platform] = rows
                save(state)
                print(platform, len(rows), "leaders, LP range", rows[0]["leaguePoints"], rows[-1]["leaguePoints"])
    for platform, rows in state.items():
        check_space()
        missing = [row for row in rows if not row.get("saved")]
        for i in range(0, len(missing), 4):
            await asyncio.gather(*(attempt(profile, client, platform, row) for row in missing[i:i+4]))
            save(state)
        print(platform, "saved", sum(bool(r.get("saved")) for r in rows))
    with SyncSessionFactory() as db:
        for platform in PLATFORMS:
            rows = state.get(platform, [])
            ids = [r["puuid"] for r in rows if r.get("saved")]
            count = len(db.scalars(select(Summoner.puuid).where(
                Summoner.region == platform, Summoner.puuid.in_(ids)
            )).all())
            if count != 20:
                raise SystemExit(f"{platform}: only {count}/20 profiles. Resume after checking logs.")


async def recent(client, platform, entry):
    entry["matches"] = await client.get_match_ids(entry["puuid"], platform, count=5, queue=420)


def match_order(state):
    """Give each region and rank one turn before requesting older games."""
    for offset in range(5):
        for rank in range(20):
            for platform, rows in state.items():
                entry = rows[rank]
                if offset < len(entry.get("matches", [])):
                    yield offset, platform, entry, entry["matches"][offset]


def ingest(state):
    done = set()
    inserted = 0
    for offset, platform, entry, match_id in match_order(state):
        if match_id in done:
            continue
        match_id = canonical_id(match_id)
        with SyncSessionFactory() as db:
            exists = db.scalar(select(Match.gameId).where(Match.riot_match_id == match_id))
        if not exists:
            check_space()
            task = celery_app.send_task(
                "worker.tasks.ingest.ingest_match", args=[match_id, platform],
                queue="ingestion", expires=300,
            )
            result = task.get(timeout=600)
            if result.get("not_found"):
                print("Unavailable game", match_id)
                continue
            inserted += int(result["inserted"])
        done.add(match_id)
        if len(done) % 25 == 0:
            print(f"Pass {offset+1}/5, {len(done)} unique games checked, {inserted} added, {size()/1e6:.2f} MB")
    print(f"Completed all passes. Checked {len(done)} unique games, added {inserted}.")


def verify(state):
    """Verify participant and timeline coverage, including games shared by multiple leaders."""
    with SyncSessionFactory.begin() as db:
        pairs = set(db.execute(text("""
            SELECT p.puuid, m.riot_match_id FROM match_participants p JOIN matches m USING ("gameId")
            WHERE p.puuid = ANY(:players)
            AND EXISTS (SELECT 1 FROM match_timeline_frames f WHERE f.match_id = p."gameId")
        """), {"players": [r["puuid"] for rows in state.values() for r in rows]}).tuples())
        for platform, rows in state.items():
            available = saved = covered = 0
            for entry in rows:
                ids = entry.get("matches", [])
                matches = [mid for mid in ids if (entry["puuid"], canonical_id(mid)) in pairs]
                available += len(ids)
                saved += len(matches)
                covered += bool(matches)
                if matches and matches[0] == ids[0]:
                    db.execute(update(Summoner).where(
                        Summoner.puuid == entry["puuid"], Summoner.match_history_cursor.is_(None)
                    ).values(match_history_cursor=ids[0]))
            print(f"{platform}: {len(rows)} leaders, {covered} with games, {saved}/{available} game links verified")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--games", action="store_true", help="Collect up to five recent games per leader")
    args = parser.parse_args()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE.read_text()) if args.resume else {}
    check_space()
    async with RiotClient(settings.riot_api_key.get_secret_value(), redis_url=settings.redis_url, background=True) as client:
        await profiles(client, state)
        print("Profiles verified", len(state) * 20)
        if args.games:
            for platform, rows in state.items():
                pending = [row for row in rows if "matches" not in row]
                for i in range(0, len(pending), 4):
                    await asyncio.gather(*(attempt(recent, client, platform, row) for row in pending[i:i+4]))
                    save(state)
                print(platform, "match lists", sum("matches" in r for r in rows))
    if args.games:
        try:
            ingest(state)
        finally:
            verify(state)
    async with Redis.from_url(settings.redis_url) as cache:
        await cache.delete(*(f"{PREFIX}leaderboard:v1:{p}" for p in [*PLATFORMS, "all"]))


if __name__ == "__main__":
    asyncio.run(main())
