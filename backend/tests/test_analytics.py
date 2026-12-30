from unittest.mock import AsyncMock, MagicMock

import pytest
from api.analytics import gold_diff
from api.champions import rating, recommendations
from db.match_identity import canonical_id, validate_payloads
from ml.predictors.draft_predictor import _confidence_from_probability
from worker.tasks import ingest


def test_draft_confidence_is_symmetric():
    assert _confidence_from_probability(0.44) == _confidence_from_probability(0.56) == "moderate"
    assert _confidence_from_probability(0.2) == _confidence_from_probability(0.8) == "high"


def test_platforms_and_payload_validation():
    assert canonical_id(" kr_123 ") == "KR_123"
    with pytest.raises(ValueError):
        canonical_id("123")
    with pytest.raises(ValueError):
        validate_payloads("NA1_123", {"metadata": {"matchId": "EUW1_123"}})


def test_same_number_different_server_and_repeated_match(monkeypatch):
    factory, client, dispatch = MagicMock(), MagicMock(), MagicMock()
    session = factory.return_value.__enter__.return_value
    session.scalars.return_value = ["NA1_123"]
    session.execute.return_value.rowcount = 1
    client.return_value.__aenter__.return_value.get_match_ids = AsyncMock(
        return_value=["NA1_123", "EUW1_123", "euw1_123"])
    monkeypatch.setattr(ingest, "SyncSessionFactory", factory)
    monkeypatch.setattr(ingest, "RiotClient", client)
    monkeypatch.setattr(ingest.ingest_match, "apply_async", dispatch)
    ingest.ingest_summoner_matches.run("player", "euw1")
    dispatch.assert_called_once()
    assert dispatch.call_args.kwargs["args"][0] == "EUW1_123"


def test_team_gold_and_missing_frames():
    data = {"players": [{"slot": 2, "team": 200}, {"slot": 7, "team": 100}],
            "frames": [{"minute": 5, "stats": {"2": {"total_gold": 1300}, "7": {"total_gold": 1100}}},
                       {"minute": 6, "stats": {"7": {"total_gold": 1800}}}]}
    assert gold_diff(data) == [{"minute": 5, "blue_gold": 1100, "red_gold": 1300, "gold_diff": -200}]


def test_real_inventory_only():
    sample = {"perks": {"styles": [{"selections": [{"perk": 8112}]}]}, "items": None,
              "opponent": 10, "win": False}
    assert not recommendations([sample])["items"]
    r = recommendations([sample, {**sample, "win": True, "items": [8, 8, 7, 0, 0, 0, 123]}])
    assert len(r["items"]) == 2
    assert r["builds"][0]["id"] == (7, 8, 8)
    inventory = {**sample, "items": [8, 8, 7, 0, 0, 0, 123]}
    assert not recommendations([inventory]*2)["pairs"]
    assert recommendations([inventory]*3)["pairs"] == [{"id": (7,8), "games": 3, "wins": 0, "winrate": 0}]
    assert r["runes"][0]["winrate"] == 50
    assert rating(1, 1) < rating(60, 100)
