import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from api.coach import COACH_SQL, coach
from db.ops_sync import upsert_timeline_frames_sync
from models.db import Match, MatchParticipant
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from utils.cache import PREFIX, PROFILE


@pytest.mark.anyio
async def test_cached_coach_belongs_to_profile():
    redis = AsyncMock()
    redis.get.return_value = '{"games": [{"id": 45}]}'
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
    session = AsyncMock()
    assert await coach("hero", request, session) == {"games": [{"id": 45}]}
    redis.get.assert_awaited_once_with(PREFIX + "coach:hero")
    session.execute.assert_not_awaited()
    assert "coach" in PROFILE


@pytest.mark.anyio
async def test_no_history(monkeypatch):
    redis = AsyncMock()
    redis.get.return_value = None
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
    session = AsyncMock()
    session.execute.return_value = MagicMock()
    session.execute.return_value.mappings.return_value = []
    save = AsyncMock()
    monkeypatch.setattr("api.coach.cache_set", save)
    assert await coach("new", request, session) == {"games": []}
    save.assert_awaited_once_with(redis, "coach:new", {"games": []}, ttl=30)


@pytest.fixture
def database():
    if not os.getenv("TEST_POSTGRES_URL"):
        pytest.skip("requires isolated PostgreSQL")
    engine = create_engine(os.environ["TEST_POSTGRES_URL"])
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


def insert_game(session, key, *, legacy=False, duplicate_role=False, queue=420, duration=1500):
    session.add(Match(gameId=key, gameDuration=duration, gameStartTimestamp=key*1000,
                      gameVersion="16.24", queueId=queue))
    session.flush()
    roles = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"] * 2
    if duplicate_role:
        roles[1] = "TOP"
    for slot in (range(1,11) if legacy else range(10,0,-1)):
        session.add(MatchParticipant(
            gameId=key, puuid=f"p{slot}", championId=slot+100,
            teamId=100 if slot<=5 else 200, riot_slot=None if legacy else slot,
            kills=int(slot<=5), deaths=0, assists=0, goldEarned=1500,
            totalDamageDealtToChampions=1200, win=slot>5, visionScore=slot,
            teamPosition=roles[slot-1], individualPosition="INVALID", perks={},
            challenges={"baronTakedowns": 0, "dragonTakedowns": 2, "riftHeraldTakedowns": 1}
            if slot!=1 else {},
        ))
    session.flush()


def frame(at, red_gold, *, omit=None):
    return {"timestamp": at, "participantFrames": [
        {"participantId": i, "totalGold": red_gold if i>5 else 1000,
         "minionsKilled": i, "jungleMinionsKilled": 2*i}
        for i in range(1,11) if i!=omit
    ]}


def rows(session, puuid):
    return session.execute(text(COACH_SQL), {"player":puuid}).mappings().all()


def test_coach_perspective_timing_and_missing_data(database):
    for key in [20, 21]:
        insert_game(database, key, legacy=key==20)
        upsert_timeline_frames_sync(database, key, [
            frame(600000, 5000, omit=4),  # Incomplete team.
            frame(900250, 1500),
            frame(928000, 7400),  # Extra partial minute must not replace the 15m checkpoint.
            frame(1080000, 1600),  # Three thousand ahead, for red only.
            frame(1200300, 1820),
            frame(1440000, 0),  # Blue leads, but less than two minutes from the end.
        ])
    red = rows(database, "p6")
    blue = rows(database, "p1")
    assert [g["id"] for g in red] == [21, 20]
    for g in red:
        assert (g["champion"], g["opponent"], g["role"]) == (106, 101, "TOP")
        assert (g["gold15"], g["cs15"], g["cs20"]) == (500, 15, 15)
        assert g["lead_minute"] == 18
        assert g["objectives"] == 3 and g["rival_objectives"] is None
        assert g["participation"] is None and g["rival_participation"] == 20
    for g in blue:
        assert g["lead_minute"] is None
        assert g["gold15"] == -500 and g["cs15"] == -15


def test_coach_scope_and_ambiguous_matchup(database):
    for key in range(1, 21):
        insert_game(database, key)
    insert_game(database, 21, duplicate_role=True)
    insert_game(database, 22, queue=440)
    insert_game(database, 23, duration=599)
    games = rows(database, "p6")
    assert len(games)==20 and games[0]["id"]==21 and games[-1]["id"]==2
    assert games[0]["opponent"] is None and games[0]["rival_vision"] is None
    assert games[1]["opponent"]==101 and games[1]["gold15"] is None
    assert games[1]["lead_minute"] is None and games[1]["cs20"] is None
