"""Exercise POST contracts without external requests, DB writes or Celery jobs."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from api import v1
from database import get_db_session
from fastapi import FastAPI


@pytest.mark.anyio
async def test_write_routes(monkeypatch):
    app = FastAPI()
    app.include_router(v1.router)
    app.state.redis = AsyncMock()
    session = AsyncMock()
    app.dependency_overrides[get_db_session] = lambda: session
    user = SimpleNamespace(puuid="player", region="na1", gameName="Summoner", tagLine="XYZ")
    riot = MagicMock()
    client = riot.return_value.__aenter__.return_value
    client.get_summoner_by_riot_id = AsyncMock(return_value=user)
    client.get_account_by_puuid = AsyncMock(return_value=user)
    monkeypatch.setattr(v1, "RiotClient", riot)
    enqueue = MagicMock(return_value=SimpleNamespace(id="task"))
    monkeypatch.setattr(v1.onboard_summoner, "delay", enqueue)
    monkeypatch.setattr(v1.refresh_summoner, "delay", enqueue)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as api:
        session.get.return_value = None
        payload = {"game_name": "Summoner", "tag_line": "XYZ", "region": "na"}
        assert (await api.post("/summoners/search", json=payload)).status_code == 202
        enqueue.assert_called_once_with("Summoner", "XYZ", "na1")
        payload["region"] = "nonsense"
        assert (await api.post("/summoners/search", json=payload)).status_code == 422
        session.scalar.return_value = None
        assert (await api.post("/summoners/player/onboard?region=na1")).status_code == 202
        session.scalar.return_value = user
        app.state.redis.set.side_effect = [True, False]
        assert (await api.post("/summoners/player/refresh")).status_code == 202
        assert (await api.post("/summoners/player/refresh")).status_code == 429
        assert enqueue.call_count == 3
        draft = {"puuid": "player", "ally_champion_ids": [1,2,3,4,5],
                 "enemy_champion_ids": [6,7,8,9,10], "player_champion_id": 1}
        monkeypatch.setattr(v1, "_require_model_files", lambda paths: None)
        monkeypatch.setattr(v1, "run_draft_prediction", AsyncMock(return_value={
            "win_probability": 0.6, "confidence": "medium", "player_champion_games": 6,
            "player_champion_winrate": 50, "note": "sample"}))
        assert (await api.post("/predict/draft", json=draft)).status_code == 200
        draft["enemy_champion_ids"][0] = 1
        assert (await api.post("/predict/draft", json=draft)).status_code == 422
        assert (await api.get("/summoners/x/matches?limit=999")).status_code == 422
        assert (await api.get("/champions?role=unknown")).status_code == 422
