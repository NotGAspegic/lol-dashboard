import os
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from api import review
from api.champions import (
    DETAIL,
    SUMMARY,
    cohort,
    grade,
    orders,
    patch_key,
    platform,
    recommendations,
    standings,
)
from db.match_events import decode_events, encode_events, summarize_events, with_fights
from fastapi import HTTPException
from models.db import Match, MatchParticipant, RankSnapshot, Summoner
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from utils.cache import PREFIX


def test_grades_numeric_patches_and_regions():
    assert sorted(["16.10", "15.24", "16.9"], key=patch_key) == ["15.24", "16.9", "16.10"]
    assert grade(9, 9) is None
    assert [grade(n, 100) for n in (60, 56, 52, 50, 46, 40)] == ["S+", "S", "A", "B", "C", "D"]
    assert platform("NA") == "na1"
    with pytest.raises(HTTPException):
        platform("americas")


def test_patch_window_has_no_future_leakage_or_imputed_gaps():
    filters = {"patches": ["16.11", "16.10", "16.9", "16.8"]}
    rows = [{"patch": patch, "matches": 100, "champion": 1, "games": n, "wins": w, "picks": n, "takedowns": 5,
                 "deaths": 1, "damage": 1000, "gold": 2000, "seconds": 300}
            for patch, n, w in [("16.9", 10, 5), ("16.10", 20, 12), ("16.11", 9, 0)]]
    all_patches = standings(rows, filters, None)
    hero = all_patches["rows"][0]
    assert hero["games"] == 39 and hero["pickrate"] == 13 and hero["change"] is None
    assert hero["history"][0] is None
    selected = standings(rows, filters, "16.10")
    assert selected["trend_patches"] == ["16.8", "16.9", "16.10"]
    hero = selected["rows"][0]
    assert (hero["games"], hero["pickrate"], hero["change"], hero["dpm"]) == (20, 20, 10, 200)
    assert not standings(rows, filters, "16.8")["rows"]


def test_skill_order_and_shop_undo_are_per_slot_and_survive_storage():
    def event(kind, stamp, slot=2, **details):
        return dict(type=kind, timestamp=stamp, participantId=slot, **details)

    raw = [event("ITEM_PURCHASED", 10, itemId=1), event("ITEM_UNDO", 11, beforeId=1),
           event("ITEM_PURCHASED", 12, itemId=8), event("ITEM_SOLD", 13, itemId=8),
           event("ITEM_UNDO", 14, beforeId=0, afterId=8), event("ITEM_PURCHASED", 15, itemId=6),
           event("ITEM_PURCHASED", 16, slot=3, itemId=1),
           event("SKILL_LEVEL_UP", 2200, skillSlot=3, levelUpType="NORMAL"),
           event("SKILL_LEVEL_UP", 2010, skillSlot=2, levelUpType="NORMAL"),
           event("SKILL_LEVEL_UP", 2100, skillSlot=4, levelUpType="EVOLVE"),
           event("SKILL_LEVEL_UP", 3000, slot=3, skillSlot=4, levelUpType="NORMAL")]
    compact = encode_events(summarize_events({"info": {"frames": [{"events": raw}]}}))
    events = decode_events(compact)
    assert orders(events, 2, (1, 6, 8)) == ((8, 6), (2, 3))
    assert all(r["kind"] == "item" for r in with_fights(events, {}))
    row = {"opponent": 9, "allies": [5, 5, 6], "win": True, "role": "TOP", "slot": 2, "perks": None,
               "items": [6, 1, 8, 0, 0, 0, 66], "events": compact}
    report = recommendations([row, {**row, "items": None, "events": None, "started": 10, "loadable": 123}])
    assert report["loadable"] == 123
    assert report["coverage"] == {"games": 2, "builds": 1, "runes": 0, "orders": 1, "skills": 1}
    assert report["orders"][0]["id"] == (8, 6)
    assert report["skills"][0]["id"] == (2, 3)
    assert report["synergies"][0]["games"] == 2


@pytest.mark.anyio
async def test_manual_timeline_load_refreshes_every_report_and_keeps_review_compatible(monkeypatch):
    roster = [{"puuid": f"p{i}", "slot": i, "team": 100 if i<=5 else 200, "champion": i+100} for i in range(1,11)]
    players = [{"puuid": p["puuid"], "participantId": p["slot"]} for p in roster]
    game = SimpleNamespace(riot_match_id="NA1_88", review_events=None)
    monkeypatch.setattr(review, "load_game", AsyncMock(return_value=(game, roster)))
    client = MagicMock()
    client.return_value.__aenter__.return_value.get_timeline = AsyncMock(return_value={
        "metadata": {"matchId":"NA1_88", "participants":[p["puuid"] for p in roster]},
        "info":{"participants":players, "frames":[{"events":[{"type": "SKILL_LEVEL_UP",
            "levelUpType": "NORMAL", "skillSlot": 2, "participantId": 1, "timestamp": 15000}]}]},
    })
    monkeypatch.setattr(review, "RiotClient", client)
    session = AsyncMock()
    session.scalar.return_value = 10
    redis = MagicMock()
    redis.set = AsyncMock(return_value=True)
    pipe = MagicMock()
    pipe.execute = AsyncMock()
    redis.pipeline.return_value.__aenter__.return_value = pipe
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
    assert await review.load_events(88, request, session) == []
    session.commit.assert_awaited_once()
    pipe.execute.assert_awaited_once()
    assert {call.args[0] for call in pipe.setex.call_args_list} == {
        PREFIX + f"champion-events:{p['champion']}" for p in roster}


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires isolated PostgreSQL")
def test_filtered_sql_preserves_the_lobby_and_excludes_ambiguous_pairs():
    engine = create_engine(os.environ["TEST_POSTGRES_URL"])
    with Session(engine) as session:
        for i, region in enumerate(["na1", "euw1"]):
            uid = f"regional{i}"
            session.add(Summoner(puuid=uid, region=region, profileIconId=1, summonerLevel=2))
            session.flush()
            session.add(RankSnapshot(puuid=uid, tier="GOLD" if not i else "SILVER", rank="I",
                                     snapshot_date=date.today(), league_points=1, wins=5, losses=1,
                                     queue_type="RANKED_SOLO_5x5"))
        for game, platform_id in [(1, "NA1_1"), (2, "KR_2"), (3, None), (4, None)]:
            session.add(Match(gameId=game, gameStartTimestamp=game, queueId=420, gameDuration=1800,
                              riot_match_id=platform_id, gameVersion="16.9.4"))
            session.flush()
            positions = ["TOP","JUNGLE","MIDDLE","BOTTOM","UTILITY"] * 2
            if game == 3:
                positions[6] = "TOP"
            for slot in range(10):
                uid = f"regional{slot}" if slot == 0 or (slot == 1 and game == 4) else f"guest{slot}"
                session.add(MatchParticipant(gameId=game, puuid=uid, championId=slot+1,
                    teamId=100 if slot < 5 else 200, riot_slot=slot+1, kills=1, deaths=1, assists=1,
                    goldEarned=1000, totalDamageDealtToChampions=200, win=slot < 5, visionScore=1,
                    teamPosition=positions[slot], individualPosition="", perks={}, challenges={}, items=[101]))
        session.flush()
        params = {"region": "na1", "tier": "GOLD", "role": "TOP", "patch": "16.9", "champion": 1, "opponent": None}
        summary = session.execute(text(cohort("GOLD","na1")+SUMMARY), params).mappings().all()
        assert {r["matches"] for r in summary} == {2}
        query = text(cohort("GOLD","na1","16.9")+DETAIL)
        report = recommendations(session.execute(query, params).mappings())
        assert report["coverage"]["games"] == 2 and report["loadable"] == 1
        assert report["opponents"] == [{"id": 6, "games": 1, "wins": 1, "winrate": 100}]
        assert {r["id"] for r in report["synergies"]} == {2,3,4,5}
        assert len(session.execute(query, {**params,"opponent":6}).all()) == 1
        assert not session.execute(query, {**params,"opponent":7}).all()
        assert len(session.execute(text(cohort("GOLD", None)+DETAIL), params).all()) == 3
        assert len(session.execute(text(cohort(None, "na1")+DETAIL), params).all()) == 2
        session.rollback()
    engine.dispose()
