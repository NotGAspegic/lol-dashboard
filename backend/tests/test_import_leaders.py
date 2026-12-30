from unittest.mock import MagicMock

import import_leaders as leaders
import pytest
from riot.client import account_base_url, regional_base_url


@pytest.mark.parametrize("region", ["oc1", "sg2", "tw2", "vn2"])
def test_sea_routing(region):
    assert account_base_url(region) == "https://asia.api.riotgames.com"
    assert regional_base_url(region) == "https://sea.api.riotgames.com"


def test_leaderboard_orders_by_lp_and_handles_duplicates():
    rows = [{"puuid": str(i), "leaguePoints": i, "wins": 1} for i in range(25)]
    rows.append(rows[24])
    assert [r["leaguePoints"] for r in leaders.top_entries(rows)] == list(range(24, 4, -1))
    with pytest.raises(ValueError):
        leaders.top_entries(rows[:19])


def test_latest_first_round_robin():
    state = {
        region: [{"matches": [f"{region}_{i}", f"{region}_{i+20}"]} for i in range(20)]
        for region in ("na1", "kr")
    }
    state["kr"][0]["matches"] = []
    ordered = [mid for _, _, _, mid in leaders.match_order(state)]
    assert ordered[:3] == ["na1_0", "na1_1", "kr_1"]
    assert ordered[38:41] == ["kr_19", "na1_20", "na1_21"]


def test_just_below_cutoff(monkeypatch):
    monkeypatch.setattr(leaders, "size", lambda: 899_999_999)
    leaders.check_space()


def test_cutoff_stops_before_dispatch(monkeypatch):
    task = MagicMock()
    monkeypatch.setattr(leaders, "size", lambda: 900_000_000)
    monkeypatch.setattr(leaders.celery_app, "send_task", task)
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalar.return_value = None
    monkeypatch.setattr(leaders, "SyncSessionFactory", factory)
    with pytest.raises(SystemExit, match="Storage cutoff"):
        leaders.ingest({"na1": [{"matches": ["NA1_1"], "puuid": "a"}] * 20})
    task.assert_not_called()
