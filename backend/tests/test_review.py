import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from api.review import WEIGHTS, checkpoints, grade_players, lanes, riot_id, swings, validated_events
from db.match_events import decode_events, encode_events, summarize_events, with_fights
from fastapi import HTTPException


def roster():
    return [dict(puuid=f"player{i}", slot=i, team=100 if i<=5 else 200, win=i<=5,
                 tier="GOLD", role="TOP", **{k:1.0 for k in WEIGHTS}) for i in range(1,11)]


def test_same_role_only_and_missing_points():
    rows = [roster()[0], roster()[5]]
    frames = [{"minute":10,"stats":{"1":{"total_gold": 5100, "cs": 65, "xp": 3100},
                                    "6":{"total_gold": 4800, "cs": 70, "xp": 3100}}},
              {"minute":15,"stats":{"1":{"total_gold": 8000, "cs": 90, "xp": 5200}}}]
    assert lanes(rows, frames)[0]["points"] == [{"minute": 10, "gold": 300, "cs": -5, "xp": 0}]
    assert lanes(rows + [roster()[1]], frames) == []
    rows[1]["role"] = "MIDDLE"
    assert not lanes(rows, frames)


def test_last_partial_minute_does_not_replace_checkpoint():
    result = MagicMock()
    result.mappings.return_value = [{"participant_id": 1,"total_gold": 900}]
    session = AsyncMock()
    session.execute.return_value = result
    snapshot = {"frames":[{"minute":15, "stats":{"1":{"total_gold":1800}}}]}
    frames = asyncio.run(checkpoints(session, 1, 934, snapshot))
    assert frames[0]["stats"]["1"]["total_gold"] == 900
    assert snapshot["frames"][0]["stats"]["1"]["total_gold"] == 1800


def test_swings_skip_holes_and_suppress_adjacent_minutes():
    curve = [{"minute": m,"gold_diff": g} for m,g in [(0,0),(1,300),(2,-1400),(3,-700),
                                                   (7,2000),(8,2800),(9,2810),(10,4800),(12,0)]]
    points = swings(curve)
    assert [p["minute"] for p in points] == [2,8,10]
    assert points[0]["reversal"] and points[0]["change"] == -1700
    assert swings([]) == []


def test_role_rank_grade_fallback_and_awards():
    players = roster()
    players[0]["tier"] = None
    players[8].update({k:15 for k in WEIGHTS})
    refs = [dict(role="TOP", tier=tier, games=90,
                 **{k:mean for k in WEIGHTS}, **{k+"_sd":1 for k in WEIGHTS})
            for tier,mean in [(None,1),("GOLD",2)]]
    result = grade_players(players, refs)
    assert result["player1"]["tier"] is None
    assert result["player1"]["badge"] == "MVP"
    assert result["player1"]["score"] == 60
    assert result["player2"]["tier"] == "GOLD"
    assert result["player2"]["score"] == 38
    assert result["player9"]["badge"] == "ACE"
    assert result["player9"]["grade"] == "S+"
    assert not grade_players(players, [])
    players[1]["role"] = "INVALID"
    assert not any(x["badge"] == "MVP" for x in grade_players(players,refs).values())


def test_timeline_compaction_and_fights():
    death = {"type": "CHAMPION_KILL","timestamp": 82000,"killerId": 1,"victimId": 6,
                 "assistingParticipantIds": [2],"position": {"x": 1000,"y": 1000}}
    events = [death, {**death,"timestamp":90000,"victimId":7},
              {**death,"timestamp":91000,"victimId":8,"position":{"x": 9500,"y": 9500}},
              {"type": "ITEM_PURCHASED","timestamp": 5000,"participantId": 1,"itemId": 2003},
              {"type": "ITEM_UNDO","timestamp": 6000,"participantId": 1,"beforeId": 2003},
              {"type": "BUILDING_KILL","timestamp": 94000,"teamId": 200,"buildingType": "TOWER_BUILDING"},
              {"type": "ELITE_MONSTER_KILL","timestamp": 99000,"killerId": 9,"monsterType": "BARON_NASHOR"},
              {"type": "WARD_PLACED","timestamp": 1111}]
    data = summarize_events({"info":{"frames":[{"events":events}]}})
    assert len(data)==7 and data[0]["action"]=="Bought" and data[1]["action"]=="Undo"
    assert decode_events(encode_events(data)) == data
    assert decode_events(encode_events([])) == []
    assert summarize_events({"info":{"frames":[{}]}}) is None
    rows = with_fights(data, {p["slot"]:p["team"] for p in roster()})
    assert [e["team"] for e in rows if e["kind"]=="objective"] == [100,200]
    assert [e for e in rows if e["kind"]=="fight"] == [
        {"kind": "fight","at": 82,"end": 90,"actors": [1,2,6,7],"blue": 2,"red": 0}]
    assert not any("x" in e for e in rows)


def test_platform_and_unordered_metadata():
    rows = roster()
    for p in rows:
        p["region"] = "NA"
    old = SimpleNamespace(riot_match_id=None)
    assert riot_id(old, rows, 123)=="NA1_123"
    rows[-1]["region"]="EUW"
    assert riot_id(old, rows, 123) is None
    payload = {"metadata":{"matchId":"NA1_123","participants":[p["puuid"] for p in rows[::-1]]},
               "info":{"frames":[{"events":[]}],
                       "participants":[{"participantId":p["slot"],"puuid":p["puuid"]} for p in rows]}}
    assert validated_events(payload,"NA1_123",rows)==[]
    with pytest.raises(HTTPException):
        validated_events(payload,"KR_123",rows)
    payload["info"]["participants"][0]["participantId"]=2
    with pytest.raises(HTTPException):
        validated_events(payload,"NA1_123",rows)
