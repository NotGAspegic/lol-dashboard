"""Use Riot match-v5 IDs for identity, retaining numeric URLs and foreign keys."""
import re

from db.match_events import encode_events, summarize_events
from models.db import Match, MatchParticipant
from models.riot_dtos import MatchDTO
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session


def canonical_id(raw: str) -> str:
    key = raw.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]{1,6}_[1-9][0-9]{0,12}", key):
        raise ValueError("Expected a qualified match ID such as NA1_123")
    return key


def validate_payloads(key: str, *payloads: dict) -> None:
    for payload in payloads:
        reported = payload.get("metadata", {}).get("matchId")
        if reported and canonical_id(reported) != key:
            raise ValueError("Unexpected Riot match identity")


def store_match(session: Session, dto: MatchDTO, key: str, timeline=None) -> tuple[int, bool]:
    key = canonical_id(key)
    raw = dto.info.gameId
    if str(raw) != key.split("_")[1]:
        raise ValueError("Match ID mismatch")
    events = encode_events(summarize_events(timeline)) if timeline else None
    # Serialize colliding suffixes only during the write transaction, after Riot I/O.
    session.execute(select(text("pg_advisory_xact_lock(CAST(:id AS bigint))")), {"id": raw})
    known = session.scalar(select(Match.gameId).where(Match.riot_match_id == key))
    if known is not None:
        if events is not None:
            session.execute(update(Match).where(
                Match.gameId == known, Match.review_events.is_distinct_from(events)
            ).values(review_events=events))
        return known, False
    existing = session.get(Match, raw)
    if existing and not existing.riot_match_id and existing.gameStartTimestamp == dto.info.gameStartTimestamp:
        roster = set(session.scalars(select(MatchParticipant.puuid).where(MatchParticipant.gameId == raw)))
        if roster and roster == {p.puuid for p in dto.participants}:
            existing.riot_match_id = key
            if events is not None:
                existing.review_events = events
            session.flush()
            return raw, False
    winners = {p.teamId for p in dto.participants if p.win}
    if winners not in ({100}, {200}):
        raise ValueError("Missing or ambiguous winning team")
    local = raw if existing is None else session.scalar(text("SELECT nextval('match_collision_id')"))
    session.add(Match(**dto.info.model_dump(exclude={"gameId"}), gameId=local,
                      riot_match_id=key, review_events=events))
    session.flush()
    return local, True
