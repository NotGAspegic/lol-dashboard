"""Run with TEST_POSTGRES_URL pointing to an empty, migrated local PostgreSQL DB."""
import os

import pytest
from api.analytics import FRAMES, ROSTER
from db.match_events import decode_events
from db.match_identity import store_match
from db.ops_sync import upsert_participants_sync, upsert_timeline_frames_sync
from models.db import Match
from models.riot_dtos import MatchDTO
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

pytestmark = pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires isolated PostgreSQL")


def match(start):
    participants = [
        {"puuid": f"player{i}", "teamId": 100 if i <= 5 else 200, "win": i <= 5,
             "participantId": i, "championId": i, "kills": 2, "deaths": 1, "assists": 3, "goldEarned": 500,
             "visionScore": 0, "totalDamageDealtToChampions": 200, "individualPosition": "TOP", "item0": 123}
        for i in range(1, 11)
    ]
    return MatchDTO.model_validate({
        "info": {"gameId": 321, "gameVersion": "1.1", "gameDuration": 1600, "gameStartTimestamp": start, "queueId": 420},
        "participants": participants,
    })


def test_platform_collision_replay_and_snapshot_join():
    engine = create_engine(os.environ["TEST_POSTGRES_URL"])
    with Session(engine) as session:
        legacy = match(50)
        session.add(Match(**legacy.info.model_dump()))
        session.flush()
        for p in legacy.participants:
            p.participantId = None
        upsert_participants_sync(session, 321, legacy.participants)
        assert store_match(session, match(50), "NA1_321") == (321, False)
        other = match(70)
        timeline = {"info": {"frames": [{"events": [
            {"type": "ITEM_PURCHASED", "timestamp": 11000, "participantId": 2, "itemId": 2003}
        ]}]}}
        local, new = store_match(session, other, "KR_321", timeline)
        assert new and local != 321
        assert store_match(session, other, "KR_321") == (local, False)
        assert decode_events(session.get(Match, local).review_events)[0]["item"] == 2003
        assert session.get(Match, 321).review_events is None
        # Exact slots must override insertion order even for identical numeric suffixes.
        upsert_participants_sync(session, local, other.participants[::-1])
        upsert_participants_sync(session, local, [])
        for key in (321, local):
            frames = [
                {"timestamp": stamp, "participantFrames": [
                    {"participantId": i, "totalGold": i*100+bonus} for i in range(1, 11)
                ]} for stamp, bonus in [(60000, 0), (82000, 25)]
            ]
            upsert_timeline_frames_sync(session, key, frames)
            first_ids = session.execute(text(
                "SELECT id FROM match_timeline_frames WHERE match_id=:id ORDER BY id"
            ), {"id":key}).scalars().all()
            upsert_timeline_frames_sync(session, key, frames)
            upsert_timeline_frames_sync(session, key, [])
            assert session.execute(text(
                "SELECT id FROM match_timeline_frames WHERE match_id=:id ORDER BY id"
            ), {"id":key}).scalars().all() == first_ids
            results = session.execute(text(f"""
                WITH games AS (SELECT "gameId" FROM matches WHERE "gameId"=:id),
                roster AS ({ROSTER}), frames AS ({FRAMES})
                SELECT puuid, team, total_gold FROM frames ORDER BY slot
            """), {"id": key}).all()
            assert len(results) == 10
            assert results[7] == ("player8", 200, 825)
        session.rollback()
    engine.dispose()
