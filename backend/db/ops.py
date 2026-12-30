from __future__ import annotations

from datetime import UTC, datetime

from db.ops_sync import upsert_participants_sync, upsert_timeline_frames_sync
from models.db import RankSnapshot, Summoner
from models.riot_dtos import LeagueEntryDTO, ParticipantDTO, SummonerDTO
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from utils.riot_identity import build_riot_id_slug


async def upsert_summoner(session, dto: SummonerDTO, region: str) -> None:
    riot_id_slug = (
        build_riot_id_slug(dto.gameName, dto.tagLine)
        if dto.gameName and dto.tagLine
        else None
    )
    payload = {
        "puuid": dto.puuid,
        "id": dto.id,
        "profileIconId": dto.profileIconId,
        "summonerLevel": dto.summonerLevel,
        "game_name": dto.gameName,
        "tag_line": dto.tagLine,
        "riot_id_slug": riot_id_slug,
        "region": region,
    }
    stmt = insert(Summoner).values(**payload)
    upsert_stmt = stmt.on_conflict_do_update(
        index_elements=[Summoner.puuid],
        set_={
            "id": stmt.excluded.id,
            "profileIconId": stmt.excluded.profileIconId,
            "summonerLevel": stmt.excluded.summonerLevel,
            "game_name": stmt.excluded.game_name if dto.gameName else Summoner.game_name,
            "tag_line": stmt.excluded.tag_line if dto.tagLine else Summoner.tag_line,
            "riot_id_slug": stmt.excluded.riot_id_slug if riot_id_slug else Summoner.riot_id_slug,
            "region": stmt.excluded.region,
            "last_updated": datetime.now(UTC),
        },
    )
    await session.execute(upsert_stmt)


async def upsert_rank_snapshots(
    session: AsyncSession,
    puuid: str,
    entries: list[LeagueEntryDTO],
    captured_at: datetime | None = None,
) -> None:
    """Upsert one daily ranked snapshot row per queue for a summoner."""
    normalized_puuid = puuid.strip()
    if not normalized_puuid or not entries:
        return

    timestamp = captured_at or datetime.now(UTC)
    snapshot_date = timestamp.date()

    rows = [
        {
            "puuid": normalized_puuid,
            "queue_type": entry.queueType,
            "tier": entry.tier,
            "rank": entry.rank,
            "league_points": entry.leaguePoints,
            "wins": entry.wins,
            "losses": entry.losses,
            "snapshot_date": snapshot_date,
            "captured_at": timestamp,
        }
        for entry in entries
    ]

    stmt = insert(RankSnapshot).values(rows)
    upsert_stmt = stmt.on_conflict_do_update(
        constraint="uq_rank_snapshots_puuid_queue_date",
        set_={
            "tier": stmt.excluded.tier,
            "rank": stmt.excluded.rank,
            "league_points": stmt.excluded.league_points,
            "wins": stmt.excluded.wins,
            "losses": stmt.excluded.losses,
            "captured_at": stmt.excluded.captured_at,
        },
    )
    await session.execute(upsert_stmt)


async def upsert_participants(
    session: AsyncSession, match_id: int, participants: list[ParticipantDTO], *, new_match: bool = False,
) -> None:
    await session.run_sync(upsert_participants_sync, match_id, participants, new_match=new_match)


async def upsert_timeline_frames(
    session: AsyncSession, match_id: int, timeline_dto: object, *, new_match: bool = False,
) -> None:
    await session.run_sync(upsert_timeline_frames_sync, match_id, timeline_dto, new_match=new_match)
