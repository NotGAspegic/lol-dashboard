from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

import httpx
from config import settings
from database import AsyncSessionFactory
from database_sync import import_limit_reached
from db.match_identity import canonical_id, store_match, validate_payloads
from db.ops import upsert_participants, upsert_summoner, upsert_timeline_frames
from models.db import Match
from models.riot_dtos import MatchDTO, validate_timeline_payload
from riot.client import RiotClient
from sqlalchemy import select
from utils.cache import invalidate_profiles

logger = logging.getLogger(__name__)

HTTP_429_RETRY_COUNT = 3
HTTP_429_RETRY_DELAY_SECONDS = 5


async def ingest_match(match_id: str, region: str, refresh_existing: bool = False) -> bool:
    """Ingest a single Riot match and its timeline into local storage.

    Returns True when a new match is inserted. When ``refresh_existing`` is
    enabled, existing matches are re-fetched and their participant/timeline
    rows are rewritten instead of being skipped.
    """
    match_id = canonical_id(match_id)
    game_id = int(match_id.split("_")[1])
    normalized_region = region.strip().lower()
    if not normalized_region:
        raise ValueError("region cannot be empty.")

    # Step 1: pre-check idempotency before making Riot API calls.
    async with AsyncSessionFactory() as session:
        if await session.run_sync(import_limit_reached):
            return False
        if await session.scalar(select(Match.gameId).where(Match.riot_match_id == match_id)) and not refresh_existing:
            logger.warning(
                "Skipping match; already exists before fetch (match_id=%s, game_id=%s, region=%s)",
                match_id,
                game_id,
                normalized_region,
            )
            return False

    # Step 2: fetch Riot payloads.
    try:
        async with RiotClient(
            settings.riot_api_key.get_secret_value(),
            redis_url=settings.redis_url, background=True,
        ) as riot_client:
            match_payload = await riot_client.get_match(match_id, normalized_region)
            timeline_payload = await riot_client.get_timeline(match_id, normalized_region)
    except Exception:
        logger.exception(
            "Failed to fetch match payloads (match_id=%s, region=%s)",
            match_id,
            normalized_region,
        )
        raise

    # Step 3: validate payloads with DTOs.
    validate_payloads(match_id, match_payload, timeline_payload)
    match_dto = MatchDTO.model_validate(match_payload)
    validated_timeline = validate_timeline_payload(timeline_payload)

    if match_dto.info.gameId != game_id:
        raise ValueError(
            f"Match ID mismatch: requested {game_id}, received {match_dto.info.gameId}."
        )

    # Steps 4 and 5: write to DB via upsert ops and commit.
    async with AsyncSessionFactory() as session:
        if await session.run_sync(import_limit_reached):
            return False
        game_id, inserted = await session.run_sync(store_match, match_dto, match_id, timeline_payload)
        if not inserted and not refresh_existing:
            await session.commit()
            logger.warning(
                "Skipping match; upsert returned not inserted (match_id=%s, game_id=%s, region=%s)",
                match_id,
                game_id,
                normalized_region,
            )
            return False

        await upsert_participants(session, game_id, match_dto.participants, new_match=inserted)
        await upsert_timeline_frames(session, game_id, validated_timeline, new_match=inserted)
        await session.commit()

    await asyncio.to_thread(invalidate_profiles, settings.redis_url, [p.puuid for p in match_dto.participants], game_id)
    logger.info(
        "Stored match (match_id=%s, game_id=%s, region=%s, participants=%s)",
        match_id,
        game_id,
        normalized_region,
        len(match_dto.participants),
    )

    return True


async def ingest_summoner(
    game_name: str,
    tag_line: str,
    region: str,
    count: int = 20,
    queue: int = 420,
    include_existing: bool = False,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """Ingest a summoner and sequentially ingest their recent matches.

    The function fetches a summoner by Riot ID, upserts the summoner row,
    fetches up to `count` recent match IDs, and calls ingest_match() for each
    match sequentially.
    """
    normalized_game_name = game_name.strip()
    normalized_tag_line = tag_line.strip()
    normalized_region = region.strip().lower()

    if not normalized_game_name:
        raise ValueError("game_name cannot be empty.")
    if not normalized_tag_line:
        raise ValueError("tag_line cannot be empty.")
    if not normalized_region:
        raise ValueError("region cannot be empty.")
    if count < 1 or count > 100:
        raise ValueError("count must be between 1 and 100.")
    if queue < 0:
        raise ValueError("queue must be >= 0.")

    # Riot summoner lookup is platform-routed; match-v5 is regional-routed.
    if normalized_region in {"americas", "asia", "europe", "sea"}:
        platform_region = settings.riot_platform.strip().lower()
    else:
        platform_region = normalized_region

    try:
        async with RiotClient(
            settings.riot_api_key.get_secret_value(),
            redis_url=settings.redis_url, background=True,
        ) as riot_client:
            summoner_dto = await riot_client.get_summoner_by_riot_id(
                game_name=normalized_game_name,
                tag_line=normalized_tag_line,
                region=platform_region,
            )
            match_ids = await riot_client.get_match_ids(
                puuid=summoner_dto.puuid,
                region=normalized_region,
                count=count,
                queue=queue,
            )
    except Exception:
        logger.exception(
            "Failed to fetch summoner or match list (game_name=%s, tag_line=%s, region=%s)",
            normalized_game_name,
            normalized_tag_line,
            normalized_region,
        )
        raise

    async with AsyncSessionFactory() as session:
        await upsert_summoner(session, summoner_dto, region=region)
        await session.commit()

    logger.info(
        "Upserted summoner and fetched match list "
        "(puuid=%s, requested_count=%s, fetched_count=%s, queue=%s)",
        summoner_dto.puuid,
        count,
        len(match_ids),
        queue,
    )

    inserted_matches = 0
    skipped_matches = 0
    failed_matches = 0
    ingestion_results: list[dict[str, Any]] = []
    total_matches = len(match_ids)

    for index, recent_match_id in enumerate(match_ids, start=1):
        if progress_callback is not None:
            try:
                progress_callback(index, total_matches, recent_match_id)
            except Exception:
                logger.warning(
                    "Progress callback failed; continuing ingestion "
                    "(match_id=%s, index=%s, total=%s)",
                    recent_match_id,
                    index,
                    total_matches,
                    exc_info=True,
                )

        attempt = 0
        while True:
            try:
                inserted = await ingest_match(
                    recent_match_id,
                    normalized_region,
                    refresh_existing=include_existing,
                )
                if inserted:
                    inserted_matches += 1
                else:
                    skipped_matches += 1

                ingestion_results.append(
                    {
                        "match_id": recent_match_id,
                        "inserted": inserted,
                    }
                )
                break
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code if exc.response is not None else None
                if status_code == 429 and attempt < HTTP_429_RETRY_COUNT:
                    attempt += 1
                    logger.warning(
                        "Rate limited during match ingestion; retrying after delay "
                        "(match_id=%s, region=%s, attempt=%s/%s, delay_seconds=%s)",
                        recent_match_id,
                        normalized_region,
                        attempt,
                        HTTP_429_RETRY_COUNT,
                        HTTP_429_RETRY_DELAY_SECONDS,
                    )
                    await asyncio.sleep(HTTP_429_RETRY_DELAY_SECONDS)
                    continue

                failed_matches += 1
                logger.exception(
                    "Match ingestion failed with HTTP error; continuing to next match "
                    "(match_id=%s, region=%s, status_code=%s)",
                    recent_match_id,
                    normalized_region,
                    status_code,
                )
                ingestion_results.append(
                    {
                        "match_id": recent_match_id,
                        "inserted": False,
                        "error": f"HTTP {status_code}",
                    }
                )
                break
            except Exception:
                failed_matches += 1
                logger.exception(
                    "Match ingestion failed with unexpected error; continuing to next match "
                    "(match_id=%s, region=%s)",
                    recent_match_id,
                    normalized_region,
                )
                ingestion_results.append(
                    {
                        "match_id": recent_match_id,
                        "inserted": False,
                        "error": "unexpected_error",
                    }
                )
                break

    logger.info(
        "Summoner ingestion run completed (puuid=%s, requested_count=%s, fetched_count=%s, "
        "queue=%s, inserted=%s, skipped=%s, failed=%s)",
        summoner_dto.puuid,
        count,
        len(match_ids),
        queue,
        inserted_matches,
        skipped_matches,
        failed_matches,
    )

    return {
        "puuid": summoner_dto.puuid,
        "requested_count": count,
        "queue": queue,
        "fetched_match_count": len(match_ids),
        "inserted_matches": inserted_matches,
        "skipped_matches": skipped_matches,
        "failed_matches": failed_matches,
        "results": ingestion_results,
    }
