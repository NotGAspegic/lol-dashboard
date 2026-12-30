import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx
from celery import shared_task
from celery.exceptions import MaxRetriesExceededError
from config import settings
from database_sync import SyncSessionFactory, import_limit_reached
from db.match_identity import canonical_id, store_match, validate_payloads
from db.ops_sync import (
    upsert_participants_sync,
    upsert_timeline_frames_sync,
)
from models.db import FailedIngestion, Match, MatchParticipant, Summoner
from models.riot_dtos import MatchDTO, validate_timeline_payload
from riot.client import RiotClient, RiotMatchNotFoundError, RiotRateLimitedError
from sqlalchemy import func, select, update
from utils.cache import invalidate_profiles

logger = logging.getLogger(__name__)

MAX_RETRIES = 3
RATE_LIMIT_RETRY_DELAY_SECONDS = 30
SERVER_ERROR_RETRY_DELAY_SECONDS = 60


def _ingest_match_on_failure(self, exc, task_id, args, kwargs, einfo):
    """Write a dead letter record when ingest_match exhausts all retries."""
    if not isinstance(exc, MaxRetriesExceededError):
        return  # only record final failures, not intermediate retries

    match_id = args[0] if args else "unknown"
    region   = args[1] if len(args) > 1 else "unknown"

    try:
        with SyncSessionFactory() as session:
            session.add(FailedIngestion(
                match_id=match_id,
                region=region,
                error_type=type(exc.__cause__).__name__ if exc.__cause__ else type(exc).__name__,
                error_message=str(exc.__cause__ or exc)[:1024],
                attempts=MAX_RETRIES + 1,
            ))
            session.commit()
        logger.error(
            "ingest_match dead-lettered after %s attempts (match_id=%s, region=%s)",
            MAX_RETRIES + 1, match_id, region,
        )
    except Exception:
        logger.exception(
            "Failed to write dead letter record (match_id=%s, region=%s)",
            match_id, region,
        )


@shared_task(
    bind=True,
    name="worker.tasks.ingest.ingest_match",
    max_retries=MAX_RETRIES,
    default_retry_delay=RATE_LIMIT_RETRY_DELAY_SECONDS,
    on_failure=_ingest_match_on_failure,
)
def ingest_match(
    self,
    match_id: str,
    region: str,
    refresh_existing: bool = False,
    background: bool = True,
) -> dict[str, Any]:
    """Fetch, validate, and persist a single match as the core ingestion unit."""
    match_id = canonical_id(match_id)
    game_id = int(match_id.split("_")[1])
    normalized_region = region.strip().lower()
    if not normalized_region:
        raise ValueError("region cannot be empty.")

    # Step 1: check if match_id already exists in DB.
    with SyncSessionFactory() as check_session:
        if import_limit_reached(check_session):
            return {"inserted": False, "skipped": True, "reason": "storage_cutoff"}
        match_exists = check_session.scalar(select(Match.gameId).where(Match.riot_match_id == match_id))
        if match_exists and not refresh_existing:
            logger.info(
                "Skipping ingest task; match already exists "
                "(match_id=%s, game_id=%s, region=%s)",
                match_id,
                game_id,
                normalized_region,
            )
            return {
                "match_id": match_id,
                "region": normalized_region,
                "inserted": False,
                "skipped": True,
                "refreshed": False,
            }

    async def _fetch_match_and_timeline() -> tuple[dict[str, Any], dict[str, Any]]:
        async with RiotClient(
            settings.riot_api_key.get_secret_value(),
            redis_url=settings.redis_url,
            background=background,
        ) as riot_client:
            match_payload = await riot_client.get_match(match_id, normalized_region)
            timeline_payload = await riot_client.get_timeline(match_id, normalized_region)
        return match_payload, timeline_payload

    try:
        # Steps 2-5 are wrapped together in one try/except:
        # 2) RiotClient reserves each HTTP request against the shared quota.
        # 3) fetch match + timeline via RiotClient
        # 4) validate with DTOs
        # 5) write to DB via sync SQLAlchemy upsert ops
        match_payload, timeline_payload = asyncio.run(_fetch_match_and_timeline())

        validate_payloads(match_id, match_payload, timeline_payload)
        match_dto = MatchDTO.model_validate(match_payload)
        validated_timeline = validate_timeline_payload(timeline_payload)

        if match_dto.info.gameId != game_id:
            raise ValueError(
                f"Match ID mismatch: requested {game_id}, received {match_dto.info.gameId}."
            )

        with SyncSessionFactory() as session:
            if import_limit_reached(session):
                return {"inserted": False, "skipped": True, "reason": "storage_cutoff"}
            game_id, inserted = store_match(session, match_dto, match_id, timeline_payload)
            refreshed = False
            if not inserted and not refresh_existing:
                session.commit()
                return {
                    "match_id": match_id,
                    "region": normalized_region,
                    "inserted": False,
                    "skipped": True,
                    "refreshed": False,
                }
            if not inserted and refresh_existing:
                refreshed = True

            upsert_participants_sync(session, game_id, match_dto.participants, new_match=inserted)
            upsert_timeline_frames_sync(session, game_id, validated_timeline, new_match=inserted)

            # Step 6: commit.
            session.commit()

        invalidate_profiles(settings.redis_url, [p.puuid for p in match_dto.participants], game_id)
    except RiotRateLimitedError as exc:
        countdown = 2 ** self.request.retries * 30
        logger.warning(
            "Rate limited during task ingest_match; retrying "
            "(match_id=%s, region=%s, retry=%s, countdown=%s)",
            match_id,
            normalized_region,
            self.request.retries + 1,
            countdown,
        )
        raise self.retry(exc=exc, countdown=countdown)
    except RiotMatchNotFoundError:
        logger.warning(
            "Match or timeline not found on Riot; skipping without retry "
            "(match_id=%s, region=%s)",
            match_id,
            normalized_region,
        )
        return {
            "match_id": match_id,
            "region": normalized_region,
            "inserted": False,
            "skipped": True,
            "not_found": True,
            "refreshed": False,
        }
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code == 404:
            logger.warning(
                "Riot returned HTTP 404; skipping without retry "
                "(match_id=%s, region=%s)",
                match_id,
                normalized_region,
            )
            return {
                "match_id": match_id,
                "region": normalized_region,
                "inserted": False,
                "skipped": True,
                "not_found": True,
                "refreshed": False,
            }
        if status_code == 429:
            retry_after = exc.response.headers.get("Retry-After")
            countdown = int(retry_after) if retry_after and retry_after.isdigit() \
                        else 2 ** self.request.retries * 30
            logger.warning(
                "HTTP 429 during task ingest_match; retrying "
                "(match_id=%s, region=%s, retry=%s, countdown=%s)",
                match_id,
                normalized_region,
                self.request.retries + 1,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown)
        if status_code is not None and 500 <= status_code < 600:
            countdown = 2 ** self.request.retries * 30
            logger.warning(
                "Riot server error during task ingest_match; retrying "
                "(match_id=%s, region=%s, status=%s, retry=%s/%s, countdown=%s)",
                match_id,
                normalized_region,
                status_code,
                self.request.retries + 1,
                MAX_RETRIES,
                countdown,
            )
            raise self.retry(
                exc=exc,
                countdown=countdown,
                max_retries=MAX_RETRIES,
            )
        raise

    return {
        "match_id": match_id,
        "region": normalized_region,
        "inserted": inserted,
        "skipped": False,
        "refreshed": refreshed,
    }


@shared_task(
    bind=True,
    name="worker.tasks.ingest.ingest_summoner_matches",
    max_retries=MAX_RETRIES,
    default_retry_delay=RATE_LIMIT_RETRY_DELAY_SECONDS,
)
def ingest_summoner_matches(
    self,
    puuid: str,
    region: str,
    count: int = 20,
    queue: int = 420,
    since_match_id: str | None = None,
    include_existing: bool = False,
    dispatch_queue: str = "ingestion",
    scheduled: bool = False,
    automatic: bool = False,
) -> dict[str, Any]:
    """Orchestrate match ingestion by dispatching one task per new match ID.

    This task intentionally does not fetch match payloads. It only:
    1) fetches recent match IDs,
    2) filters out IDs already in DB,
    3) dispatches ingest_match subtasks for the remaining IDs.
    """

    normalized_puuid = puuid.strip()
    normalized_region = region.strip().lower()

    if not normalized_puuid:
        raise ValueError("puuid cannot be empty.")
    if not normalized_region:
        raise ValueError("region cannot be empty.")
    if count < 1 or count > 100:
        raise ValueError("count must be between 1 and 100.")
    if queue < 0:
        raise ValueError("queue must be >= 0.")
    normalized_dispatch_queue = dispatch_queue.strip()
    if not normalized_dispatch_queue:
        raise ValueError("dispatch_queue cannot be empty.")

    normalized_since_match_id: str | None = None
    if since_match_id is not None:
        normalized_since_match_id = since_match_id.strip()
        if not normalized_since_match_id:
            raise ValueError("since_match_id cannot be empty when provided.")
        normalized_since_match_id = canonical_id(normalized_since_match_id)

    background = normalized_dispatch_queue != "priority_ingestion"
    window = {}
    if automatic:
        with SyncSessionFactory() as session:
            if import_limit_reached(session):
                return {"dispatched_count": 0, "dispatched_tasks": [], "cursor_updated": False,
                        "reason": "storage_cutoff"}
            latest = session.scalar(select(func.max(Match.gameStartTimestamp)).join(
                MatchParticipant, MatchParticipant.gameId == Match.gameId
            ).where(MatchParticipant.puuid == normalized_puuid, Match.queueId == queue))
        if latest:
            # Overlap covers a delayed result. Existing qualified IDs are skipped below.
            window["start_time"] = max(0, latest // 1000 - 7200)
        else:
            count = min(count, 5)

    async def _fetch_match_ids() -> list[str]:
        async with RiotClient(
            settings.riot_api_key.get_secret_value(),
            redis_url=settings.redis_url, background=background,
        ) as riot_client:
            return await riot_client.get_match_ids(
                puuid=normalized_puuid,
                region=normalized_region,
                count=count,
                queue=queue,
                **window,
            )

    try:
        fetched_match_ids = asyncio.run(_fetch_match_ids())
    except RiotRateLimitedError as exc:
        countdown = RATE_LIMIT_RETRY_DELAY_SECONDS
        logger.warning(
            "Rate limited during ingest_summoner_matches; retrying "
            "(puuid=%s, region=%s, retry=%s, countdown=%s)",
            normalized_puuid,
            normalized_region,
            self.request.retries + 1,
            countdown,
        )
        raise self.retry(exc=exc, countdown=countdown)
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        if status_code == 404:
            logger.warning(
                "Riot returned HTTP 404 for match ID list; skipping without retry "
                "(puuid=%s, region=%s)",
                normalized_puuid,
                normalized_region,
            )
            return {
                "puuid": normalized_puuid,
                "region": normalized_region,
                "requested_count": count,
                "queue": queue,
                "fetched_match_count": 0,
                "new_match_count": 0,
                "dispatched_count": 0,
                "not_found": True,
                "dispatched_tasks": [],
            }
        if status_code == 429:
            countdown = RATE_LIMIT_RETRY_DELAY_SECONDS
            logger.warning(
                "HTTP 429 during ingest_summoner_matches; retrying "
                "(puuid=%s, region=%s, retry=%s, countdown=%s)",
                normalized_puuid,
                normalized_region,
                self.request.retries + 1,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown)
        if status_code is not None and 500 <= status_code < 600:
            countdown = SERVER_ERROR_RETRY_DELAY_SECONDS
            logger.warning(
                "Riot server error during ingest_summoner_matches; retrying "
                "(puuid=%s, region=%s, status=%s, retry=%s/%s, countdown=%s)",
                normalized_puuid,
                normalized_region,
                status_code,
                self.request.retries + 1,
                MAX_RETRIES,
                countdown,
            )
            raise self.retry(exc=exc, countdown=countdown, max_retries=MAX_RETRIES)
        raise

    # A cursor may have been queued without the match ever being committed.
    # Check the whole window in one indexed lookup, including the cursor itself.
    keys = list(dict.fromkeys(canonical_id(mid) for mid in fetched_match_ids))
    existing_game_ids = set()
    if keys:
        with SyncSessionFactory() as session:
            existing_game_ids = set(session.scalars(
                select(Match.riot_match_id).where(Match.riot_match_id.in_(keys))
            ))
            # Legacy games lack platform keys. Require the exact requesting
            # participant as well as a unique suffix in this Riot history.
            by_number: dict[int, list[str]] = {}
            for key in keys:
                by_number.setdefault(int(key.split("_")[1]), []).append(key)
            legacy = session.scalars(
                select(Match.gameId).join(MatchParticipant)
                .where(Match.riot_match_id.is_(None), Match.gameId.in_(by_number.keys()),
                       MatchParticipant.puuid == normalized_puuid)
            )
            for number in legacy:
                candidates = by_number.get(number, [])
                if len(candidates) == 1:
                    existing_game_ids.add(candidates[0])
    cursor_found = normalized_since_match_id in keys and normalized_since_match_id in existing_game_ids
    # Also recover any uncommitted games behind a successfully stored cursor.
    candidate_match_ids = keys
    new_match_ids = [mid for mid in candidate_match_ids if mid not in existing_game_ids]
    target_match_ids = candidate_match_ids if include_existing else new_match_ids

    # Leave the cursor untouched if storage filled while this batch was queued.
    if scheduled and target_match_ids:
        with SyncSessionFactory() as session:
            if import_limit_reached(session):
                return {
                    "dispatched_count": 0,
                    "dispatched_tasks": [],
                    "cursor_updated": False,
                    "reason": "storage_cutoff",
                }

    dispatched_tasks: list[dict[str, str]] = []
    for i, target_match_id in enumerate(target_match_ids):
        countdown = i * 3
        async_result = ingest_match.apply_async(
            args=[target_match_id, normalized_region],
            kwargs={"refresh_existing": include_existing, "background": background},
            countdown=countdown,
            queue=normalized_dispatch_queue,
        )
        dispatched_tasks.append(
            {
                "match_id": target_match_id,
                "task_id": async_result.id,
                "countdown": str(countdown),
            }
        )

    newest_match_id_in_batch = keys[0] if new_match_ids else None
    cursor_updated = False
    if newest_match_id_in_batch is not None:
        with SyncSessionFactory() as session:
            update_result = session.execute(
                update(Summoner)
                .where(Summoner.puuid == normalized_puuid)
                .values(match_history_cursor=newest_match_id_in_batch)
            )
            session.commit()
            updated_rows = update_result.rowcount if update_result.rowcount is not None else 0
            cursor_updated = updated_rows > 0

        if not cursor_updated:
            logger.warning(
                "No summoner row updated for cursor save "
                "(puuid=%s, region=%s, cursor=%s)",
                normalized_puuid,
                normalized_region,
                newest_match_id_in_batch,
            )

    logger.info(
        "Dispatched ingest_match subtasks (puuid=%s, region=%s, requested_count=%s, "
        "fetched=%s, candidate=%s, existing=%s, dispatched=%s, include_existing=%s, "
        "since_match_id=%s, cursor_found=%s, newest_match_id_in_batch=%s, cursor_updated=%s)",
        normalized_puuid,
        normalized_region,
        count,
        len(fetched_match_ids),
        len(candidate_match_ids),
        len(existing_game_ids),
        len(dispatched_tasks),
        include_existing,
        normalized_since_match_id,
        cursor_found,
        newest_match_id_in_batch,
        cursor_updated,
    )

    return {
        "puuid": normalized_puuid,
        "region": normalized_region,
        "requested_count": count,
        "queue": queue,
        "include_existing": include_existing,
        "dispatch_queue": normalized_dispatch_queue,
        "since_match_id": normalized_since_match_id,
        "cursor_found": cursor_found,
        "fetched_match_count": len(fetched_match_ids),
        "candidate_match_count": len(candidate_match_ids),
        "new_match_count": len(new_match_ids),
        "dispatched_count": len(dispatched_tasks),
        "newest_match_id_in_batch": newest_match_id_in_batch,
        "cursor_updated": cursor_updated,
        "dispatched_tasks": dispatched_tasks,
    }








@shared_task(
    name="worker.tasks.ingest.retry_failed_ingestions",
)
def retry_failed_ingestions() -> dict[str, Any]:
    """Periodic task: re-dispatch failed ingestions that are less than 7 days old."""
    from datetime import timedelta

    from sqlalchemy import delete

    cutoff = datetime.now(UTC) - timedelta(days=7)

    with SyncSessionFactory() as session:
        if import_limit_reached(session):
            return {"retried": 0, "expired_deleted": 0, "reason": "storage_cutoff"}
        rows = session.execute(
            select(FailedIngestion).where(FailedIngestion.failed_at >= cutoff)
        ).scalars().all()

        if not rows:
            logger.info("retry_failed_ingestions: nothing to retry")
            return {"retried": 0, "expired_deleted": 0}

        for i, record in enumerate(rows):
            ingest_match.apply_async(
                args=[record.match_id, record.region],
                countdown=i * 5,
                queue="ingestion",
            )

        # delete retried rows — if they fail again they'll be re-written by on_failure
        retried_ids = [r.id for r in rows]
        session.execute(
            delete(FailedIngestion).where(FailedIngestion.id.in_(retried_ids))
        )

        # also clean up records older than 7 days
        expired = session.execute(
            delete(FailedIngestion).where(FailedIngestion.failed_at < cutoff)
        ).rowcount

        session.commit()

    logger.info(
        "retry_failed_ingestions: retried=%s expired_deleted=%s",
        len(rows), expired,
    )
    return {"retried": len(rows), "expired_deleted": expired}
