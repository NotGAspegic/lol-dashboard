import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from celery import shared_task
from config import settings
from database_sync import (
    DEFAULT_IMPORT_LIMIT_MB,
    SyncSessionFactory,
    database_size_bytes,
    import_limit_reached,
)
from db.ops_sync import upsert_rank_snapshots_sync, upsert_summoner_sync
from models.db import Summoner
from models.riot_dtos import SummonerDTO
from riot.client import RiotClient
from sqlalchemy import select
from utils.cache import invalidate_profiles
from utils.operations import OPS, connection, report, sample_size

from worker.tasks.ingest import ingest_summoner_matches

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RATE_LIMIT_RETRY_DELAY_SECONDS = 30
SERVER_ERROR_RETRY_DELAY_SECONDS = 60


def _normalize_regions(region: str) -> tuple[str, str]:
    """Return (regional_route, platform_route) for Riot API calls."""
    normalized_region = region.strip().lower()
    if not normalized_region:
        raise ValueError("region cannot be empty.")

    if normalized_region in {"americas", "asia", "europe", "sea"}:
        platform_region = settings.riot_platform.strip().lower()
    else:
        platform_region = normalized_region

    return normalized_region, platform_region


async def _fetch_ranked_entries(
    *,
    puuid: str,
    platform_region: str,
    background: bool = False,
) -> list:
    if not puuid:
        return []

    async with RiotClient(
        settings.riot_api_key.get_secret_value(),
        redis_url=settings.redis_url, background=background,
    ) as riot_client:
        return await riot_client.get_ranked_entries_by_puuid(
            puuid=puuid,
            region=platform_region,
        )


@shared_task(
    bind=True,
    name="worker.tasks.refresh.refresh_summoner",
    max_retries=MAX_RETRIES,
    default_retry_delay=RATE_LIMIT_RETRY_DELAY_SECONDS,
)
def refresh_summoner(
    self,
    puuid: str,
    region: str,
    count: int = 20,
    queue: int = 420,
    dispatch_queue: str = "ingestion",
    scheduled: bool = False,
) -> dict[str, Any]:
    """Refresh profile data and trigger incremental match fanout from stored cursor."""
    normalized_puuid = puuid.strip()
    normalized_region, platform_region = _normalize_regions(region)

    if not normalized_puuid:
        raise ValueError("puuid cannot be empty.")
    if count < 1 or count > 100:
        raise ValueError("count must be between 1 and 100.")
    if queue < 0:
        raise ValueError("queue must be >= 0.")
    normalized_dispatch_queue = dispatch_queue.strip()
    if not normalized_dispatch_queue:
        raise ValueError("dispatch_queue cannot be empty.")

    background = normalized_dispatch_queue != "priority_ingestion"
    with SyncSessionFactory() as session:
        # A scheduled player may wait hours in Redis after the first size check.
        if scheduled and import_limit_reached(session):
            return {"dispatched": False, "reason": "storage_cutoff"}
        stored_cursor = session.scalar(
            select(Summoner.match_history_cursor).where(Summoner.puuid == normalized_puuid)
        )

    async def _fetch_summoner_profile() -> SummonerDTO:
        async with RiotClient(
            settings.riot_api_key.get_secret_value(),
            redis_url=settings.redis_url, background=background,
        ) as riot_client:
            summoner = await riot_client.get_summoner_by_puuid(
                puuid=normalized_puuid,
                region=platform_region,
            )
            account = await riot_client.get_account_by_puuid(
                puuid=normalized_puuid,
                region=platform_region,
            )
            summoner.gameName = account.gameName
            summoner.tagLine = account.tagLine
            return summoner

    try:
        summoner_dto = asyncio.run(_fetch_summoner_profile())
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code == 404:
            logger.warning(
                "Riot returned HTTP 404 for summoner refresh; skipping without retry "
                "(puuid=%s, platform_region=%s)",
                normalized_puuid,
                platform_region,
            )
            return {
                "puuid": normalized_puuid,
                "region": normalized_region,
                "platform_region": platform_region,
                "since_match_id": stored_cursor,
                "dispatched": False,
                "not_found": True,
            }
        if status_code == 429:
            countdown = RATE_LIMIT_RETRY_DELAY_SECONDS
            logger.warning(
                "HTTP 429 during refresh_summoner; retrying "
                "(puuid=%s, platform_region=%s, retry=%s, countdown=%s)",
                normalized_puuid,
                platform_region,
                self.request.retries + 1,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown)
        if status_code is not None and 500 <= status_code < 600:
            countdown = SERVER_ERROR_RETRY_DELAY_SECONDS
            logger.warning(
                "Riot server error during refresh_summoner; retrying "
                "(puuid=%s, platform_region=%s, status=%s, retry=%s/%s, countdown=%s)",
                normalized_puuid,
                platform_region,
                status_code,
                self.request.retries + 1,
                MAX_RETRIES,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown, max_retries=MAX_RETRIES)
        raise

    if summoner_dto.puuid != normalized_puuid:
        raise ValueError(
            f"Summoner refresh puuid mismatch: requested {normalized_puuid}, received {summoner_dto.puuid}."
        )

    # Quota waits must never hold a transaction or a row lock.
    ranked_entries = asyncio.run(_fetch_ranked_entries(
        puuid=normalized_puuid, platform_region=platform_region, background=background,
    ))
    with SyncSessionFactory() as session:
        if scheduled and import_limit_reached(session):
            return {"dispatched": False, "reason": "storage_cutoff"}
        upsert_summoner_sync(session, summoner_dto, region=normalized_region)
        upsert_rank_snapshots_sync(session, normalized_puuid, ranked_entries)
        session.commit()

    fanout_async = ingest_summoner_matches.apply_async(
        args=[normalized_puuid, normalized_region],
        kwargs={
            "count": count,
            "queue": queue,
            "since_match_id": stored_cursor,
            "dispatch_queue": normalized_dispatch_queue,
            "scheduled": scheduled,
            "automatic": scheduled and background,
        },
        queue=normalized_dispatch_queue,
    )

    logger.info(
        "Refreshed summoner profile and dispatched incremental fanout "
        "(puuid=%s, region=%s, platform_region=%s, since_match_id=%s, fanout_task_id=%s)",
        normalized_puuid,
        normalized_region,
        platform_region,
        stored_cursor,
        fanout_async.id,
    )

    invalidate_profiles(settings.redis_url, [normalized_puuid])

    return {
        "puuid": normalized_puuid,
        "region": normalized_region,
        "platform_region": platform_region,
        "since_match_id": stored_cursor,
        "fanout_task_id": fanout_async.id,
        "dispatch_queue": normalized_dispatch_queue,
        "dispatched": True,
        "profile": {
            "id": summoner_dto.id,
            "profileIconId": summoner_dto.profileIconId,
            "summonerLevel": summoner_dto.summonerLevel,
        },
        "ranked_snapshots_updated": True,
    }
    



@shared_task(
    bind=True,
    name="worker.tasks.refresh.onboard_summoner",
    max_retries=MAX_RETRIES,
    default_retry_delay=RATE_LIMIT_RETRY_DELAY_SECONDS,
)
def onboard_summoner(
    self,
    game_name: str,
    tag_line: str,
    region: str,
    queue: int = 420,
) -> dict[str, Any]:
    """Run first-time onboarding with up to 20 recent matches."""
    normalized_game_name = game_name.strip()
    normalized_tag_line = tag_line.strip()
    normalized_region, platform_region = _normalize_regions(region)

    if not normalized_game_name:
        raise ValueError("game_name cannot be empty.")
    if not normalized_tag_line:
        raise ValueError("tag_line cannot be empty.")
    if queue < 0:
        raise ValueError("queue must be >= 0.")

    async def _fetch_summoner_profile() -> SummonerDTO:
        async with RiotClient(
            settings.riot_api_key.get_secret_value(),
            redis_url=settings.redis_url,
        ) as riot_client:
            return await riot_client.get_summoner_by_riot_id(
                game_name=normalized_game_name,
                tag_line=normalized_tag_line,
                region=platform_region,
            )

    try:
        summoner_dto = asyncio.run(_fetch_summoner_profile())
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code == 404:
            logger.warning(
                "Riot returned HTTP 404 for summoner onboarding; skipping without retry "
                "(game_name=%s, tag_line=%s, platform_region=%s)",
                normalized_game_name,
                normalized_tag_line,
                platform_region,
            )
            return {
                "game_name": normalized_game_name,
                "tag_line": normalized_tag_line,
                "region": normalized_region,
                "platform_region": platform_region,
                "dispatched": False,
                "not_found": True,
            }
        if status_code == 429:
            countdown = RATE_LIMIT_RETRY_DELAY_SECONDS
            logger.warning(
                "HTTP 429 during onboard_summoner; retrying "
                "(game_name=%s, tag_line=%s, platform_region=%s, retry=%s, countdown=%s)",
                normalized_game_name,
                normalized_tag_line,
                platform_region,
                self.request.retries + 1,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown)
        if status_code is not None and 500 <= status_code < 600:
            countdown = SERVER_ERROR_RETRY_DELAY_SECONDS
            logger.warning(
                "Riot server error during onboard_summoner; retrying "
                "(game_name=%s, tag_line=%s, platform_region=%s, status=%s, retry=%s/%s, countdown=%s)",
                normalized_game_name,
                normalized_tag_line,
                platform_region,
                status_code,
                self.request.retries + 1,
                MAX_RETRIES,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown, max_retries=MAX_RETRIES)
        raise

    with SyncSessionFactory() as session:
        existing_puuid = session.scalar(
            select(Summoner.puuid).where(Summoner.puuid == summoner_dto.puuid)
        )
        if existing_puuid is not None:
            logger.info(
                "Skipping onboard_summoner; summoner already tracked "
                "(puuid=%s, region=%s)",
                summoner_dto.puuid,
                normalized_region,
            )
            return {
                "puuid": summoner_dto.puuid,
                "region": normalized_region,
                "platform_region": platform_region,
                "already_tracked": True,
                "dispatched": False,
            }

    ranked_entries = asyncio.run(_fetch_ranked_entries(
        puuid=summoner_dto.puuid, platform_region=platform_region,
    ))
    with SyncSessionFactory() as session:
        if import_limit_reached(session):
            return {"dispatched": False, "reason": "storage_cutoff"}
        upsert_summoner_sync(session, summoner_dto, region=normalized_region)
        upsert_rank_snapshots_sync(session, summoner_dto.puuid, ranked_entries)
        session.commit()

    fanout_async = ingest_summoner_matches.apply_async(
        args=[summoner_dto.puuid, normalized_region],
        kwargs={
            "count": 20,
            "queue": queue,
            "since_match_id": None,
            "dispatch_queue": "priority_ingestion",
        },
        queue="priority_ingestion",
    )

    logger.info(
        "Onboarded summoner and dispatched full fanout "
        "(puuid=%s, region=%s, platform_region=%s, requested_count=%s, fanout_task_id=%s)",
        summoner_dto.puuid,
        normalized_region,
        platform_region,
        20,
        fanout_async.id,
    )

    return {
        "puuid": summoner_dto.puuid,
        "region": normalized_region,
        "platform_region": platform_region,
        "requested_count": 20,
        "fanout_task_id": fanout_async.id,
        "already_tracked": False,
        "dispatched": True,
        "profile": {
            "id": summoner_dto.id,
            "profileIconId": summoner_dto.profileIconId,
            "summonerLevel": summoner_dto.summonerLevel,
        },
        "ranked_snapshots_updated": True,
    }


@shared_task(
    bind=True,
    name="worker.tasks.refresh.snapshot_summoner_rank",
    max_retries=MAX_RETRIES,
    default_retry_delay=RATE_LIMIT_RETRY_DELAY_SECONDS,
)
def snapshot_summoner_rank(
    self,
    puuid: str,
    region: str,
) -> dict[str, Any]:
    """Fetch current ranked queue data and persist a daily snapshot for one tracked summoner."""
    normalized_puuid = puuid.strip()
    _, platform_region = _normalize_regions(region)

    with SyncSessionFactory() as session:
        summoner = session.scalar(select(Summoner).where(Summoner.puuid == normalized_puuid))
        if summoner is None:
            return {"puuid": normalized_puuid, "snapshotted": False, "missing": True}

    try:
        ranked_entries = asyncio.run(
            _fetch_ranked_entries(
                puuid=normalized_puuid,
                platform_region=platform_region,
            )
        )
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code == 429:
            raise self.retry(exc=exc, countdown=RATE_LIMIT_RETRY_DELAY_SECONDS)
        if status_code is not None and 500 <= status_code < 600:
            raise self.retry(exc=exc, countdown=SERVER_ERROR_RETRY_DELAY_SECONDS, max_retries=MAX_RETRIES)
        raise

    with SyncSessionFactory() as session:
        upsert_rank_snapshots_sync(session, normalized_puuid, ranked_entries)
        session.commit()

    invalidate_profiles(settings.redis_url, [normalized_puuid])

    return {
        "puuid": normalized_puuid,
        "snapshotted": True,
        "queues": [entry.queueType for entry in ranked_entries],
    }


@shared_task(
    name="worker.tasks.refresh.refresh_all_tracked_summoners",
)
def refresh_all_tracked_summoners() -> dict[str, Any]:
    """Claim a small rolling batch. Never enqueue the whole tracked table."""
    client = connection()
    batch = settings.auto_refresh_batch

    def finish(reason, dispatched=0):
        report("scheduler", reason=reason, dispatched=dispatched)
        return {"dispatched": dispatched, "reason": reason}

    if not client.set(OPS + "tick", "1", nx=True, ex=55):
        return {"dispatched": 0, "reason": "duplicate_tick"}
    if not settings.auto_refresh_enabled:
        return finish("disabled")
    if client.get(OPS + "riot-denied"):
        return finish("riot_denied")
    if client.llen("ingestion") >= batch * 2:
        return finish("backlog")
    # Avoid continuously waking an idle database. Changing the cutoff or
    # refresh window takes effect immediately on the next worker restart.
    rest_key = OPS + f"rest:{settings.auto_refresh_hours}:{DEFAULT_IMPORT_LIMIT_MB}"
    rest = client.get(rest_key)
    if rest in ("idle", "storage_cutoff"):
        return finish(rest)
    cursor = client.get(OPS + "cursor") or ""
    cutoff = datetime.now(UTC) - timedelta(hours=settings.auto_refresh_hours)
    with SyncSessionFactory() as db:
        used = database_size_bytes(db)
        sample_size(client, used, time.time())
        if used >= DEFAULT_IMPORT_LIMIT_MB * 1_000_000:
            client.setex(rest_key, 900, "storage_cutoff")
            return finish("storage_cutoff")
        # Keyset rotation also moves past accounts that consistently return 404.
        rows = db.execute(
            select(Summoner.puuid, Summoner.region)
            .where(Summoner.last_updated < cutoff)
            .order_by(Summoner.puuid <= cursor, Summoner.puuid)
            .limit(batch * 4)
        ).all()

    if not rows:
        client.setex(rest_key, 900, "idle")
        return finish("idle")

    dispatched = 0
    for puuid, region in rows:
        if client.set(OPS + "lease:" + puuid, "1", nx=True, ex=900):
            refresh_summoner.apply_async(
                args=[puuid, region], kwargs={"scheduled": True},
                queue="ingestion", expires=300,
            )
            dispatched += 1
        if dispatched == batch:
            break
    client.setex(OPS + "cursor", 86400, puuid)
    return finish("dispatched" if dispatched else "leased", dispatched)


@shared_task(
    name="worker.tasks.refresh.snapshot_all_ranked_histories_weekly",
)
def snapshot_all_ranked_histories_weekly() -> dict[str, Any]:
    """Dispatch weekly rank snapshot jobs for all tracked summoners."""
    with SyncSessionFactory() as db:
        rows = db.execute(
            select(Summoner.puuid, Summoner.region)
        ).all()

    if not rows:
        logger.info("snapshot_all_ranked_histories_weekly: no eligible summoners")
        return {"dispatched": 0}

    for index, (puuid, region) in enumerate(rows):
        snapshot_summoner_rank.apply_async(
            args=[puuid, region],
            countdown=index * 5,
            queue="refresh",
        )

    logger.info(
        "snapshot_all_ranked_histories_weekly dispatched %s rank snapshot jobs",
        len(rows),
    )
    return {"dispatched": len(rows)}
