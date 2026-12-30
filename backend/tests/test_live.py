import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from api import live
from fastapi import HTTPException
from riot.client import RiotClient


@pytest.mark.anyio
async def test_platform_route_and_only_404_is_idle():
    async with RiotClient("test", rate_limiter=MagicMock()) as client:
        request = httpx.Request("GET", "https://example.invalid")
        client._get_with_rate_limit = AsyncMock(side_effect=[
            httpx.Response(404, request=request), httpx.Response(403, request=request),
            httpx.Response(200, request=request, json={}),
        ])
        assert await client.get_active_game("id/abc", "na1") is None
        client._get_with_rate_limit.assert_awaited_once_with(
            url="https://na1.api.riotgames.com/lol/spectator/v5/active-games/by-summoner/id%2Fabc",
            region="na1")
        with pytest.raises(httpx.HTTPStatusError):
            await client.get_active_game("id/abc", "na1")
        with pytest.raises(ValueError):
            await client.get_active_game("id/abc", "na1")
        with pytest.raises(ValueError):
            await client.get_active_game("id/abc", "invalid")


def test_active_game_is_sanitized():
    raw = {"gameId": 10, "gameQueueConfigId": 420, "gameStartTime": 5000,
           "observers": {"encryptionKey": "private"},
           "participants": [{"teamId": 100, "championId": 107, "puuid": "player", "riotId": "Player#NA"},
                            {"teamId": 200, "championId": 1, "puuid": "other"}]}
    result = live.game_summary(raw, "player", 75000)
    assert result["elapsed"] == 70
    assert result["players"][0]["profile"] == "player"
    assert result["players"][0]["subject"]
    assert result["players"][0]["name"] == "Player#NA"
    assert "other" not in str(result)
    assert result["players"][1]["name"] is None
    assert "puuid" not in str(result) and "private" not in str(result)
    assert live.game_summary({**raw, "gameType": "CUSTOM_GAME"}, "player", 1) == {"status": "private"}
    assert live.game_summary({"gameId": 1, "gameLength": -1}, "player", 1)["elapsed"] is None


@asynccontextmanager
async def unlocked(*args, **kwargs):
    yield


@pytest.mark.anyio
@pytest.mark.parametrize("response,expected", [(None, "idle"), (TimeoutError(), "unavailable"),
                                               ({"gameId": 45, "gameLength": 120}, "live")])
async def test_live_status_and_cache(monkeypatch, response, expected):
    session = AsyncMock()
    session.scalar.return_value = "kr"
    cache = SimpleNamespace(lock=unlocked)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=cache)))
    fetch = AsyncMock(return_value=response)
    if isinstance(response, Exception):
        fetch.side_effect = response
    monkeypatch.setattr(live.RiotClient, "get_active_game", fetch)
    cached = AsyncMock(return_value=None)
    write = AsyncMock()
    monkeypatch.setattr(live, "cache_get", cached)
    monkeypatch.setattr(live, "cache_set", write)
    result = await live.live_game("player", request, session)
    assert result["status"] == expected
    write.assert_awaited_once_with(cache, "live-game:player", result, ttl=15)
    cached.return_value = result
    assert await live.live_game("player", request, session) == result
    fetch.assert_awaited_once_with("player", "kr")
    session.scalar.assert_awaited_once()
    cached.return_value = None
    session.scalar.return_value = None
    with pytest.raises(HTTPException) as exc:
        await live.live_game("missing", request, session)
    assert exc.value.status_code == 404

def test_matchup_assignment_and_details():
    players = [{"teamId": team, "championId": champ, "spell1Id": 11 if champ == 4 else 4}
               for team in (100, 200) for champ in (3, 5, 1, 4, 2)]
    players[0].update(riotId="Name#NA1", puuid="id", perks={"perkIds": [8005, 8009], "perkSubStyle": 8300})
    game = {"gameId": 1, "gameQueueConfigId": 420, "mapId": 11, "participants": players,
            "bannedChampions": [{"championId": -1}, {"championId": 50, "teamId": 200}]}
    champs = {"1": {"Top": 50}, "2": {"Mid": 100}, "3": {"ADC": 60}, "5": {"Support": 80}}
    history = {"id": [{"champion": 3, "role": "ADC", "win": True, "kills": 4, "assists": 3, "deaths": 2}]}
    result = live.game_summary(game, "id", 100, champions=champs, history=history)
    assert [p["role"] for p in result["players"]] == ["ADC", "Support", "Top", "Jungle", "Mid"] * 2
    assert result["players"][0]["form"] == {"games": 1, "wins": 1, "kda": 3.5}
    assert result["players"][0]["keystone"] == 8005
    assert result["players"][0]["secondary"] == 8300
    assert result["bans"] == [{"team": 200, "champion": 50}]
    players[0]["teamPosition"] = "MIDDLE"
    assert live.game_summary(game, "id", 100, champions=champs)["players"][0]["role"] == "Mid"
    for other in ({"gameQueueConfigId": 450}, {"mapId": 12}, {"participants": players[:-1]}):
        assert all(p["role"] is None for p in live.game_summary({**game, **other}, "id", 100)["players"])


@pytest.mark.anyio
async def test_only_public_players_have_previews(monkeypatch):
    from api.v1 import get_summoner
    redis, session = MagicMock(), AsyncMock()
    player = {"puuid": "visible", "riotId": "Player #NA", "profileIconId": 123}
    raw = {"gameId": 10, "participants": [player, {"puuid": "hidden", "riotId": "Lulu"}]}
    write, lookup = AsyncMock(), AsyncMock(return_value=({}, {}))
    monkeypatch.setattr(live, "cache_set", write)
    monkeypatch.setattr(live, "player_context", lookup)
    await live.enrich_game({**raw, "gameType": "CUSTOM_GAME"}, "id", 0, "na1", session, redis)
    write.assert_not_called()
    lookup.assert_not_called()
    game = await live.enrich_game(raw, "id", 0, "na1", session, redis)
    assert game["players"][1]["name"] is None
    lookup.assert_awaited_once_with(session, ["visible"])
    write.assert_awaited_once()
    assert write.await_args.args[1] == "live-profile:visible"
    session.scalar.return_value = None
    monkeypatch.setattr("api.v1.cache_get", AsyncMock(side_effect=[None, write.await_args.args[2]]))
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
    result = await get_summoner("visible", request, session)
    assert result.preview and result.game_name == "Player" and result.tag_line == "NA"


@pytest.mark.anyio
async def test_quota_wait_survives_polling(monkeypatch):
    session = AsyncMock()
    session.scalar.return_value = "na1"
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=SimpleNamespace(lock=unlocked))))
    ready = asyncio.Event()

    async def delayed(*args):
        await ready.wait()

    fetch = AsyncMock(side_effect=delayed)
    monkeypatch.setattr(live.RiotClient, "get_active_game", fetch)
    monkeypatch.setattr(live, "cache_get", AsyncMock(return_value=None))
    monkeypatch.setattr(live, "cache_set", AsyncMock())
    monkeypatch.setattr(live, "FOREGROUND_SECONDS", 0)
    for _ in range(2):
        result = await live.live_game("queued", request, session)
        assert result["status"] == "checking"
    ready.set()
    task = live._pending["live-game:queued"]
    assert (await task)["status"] == "idle"
    fetch.assert_awaited_once()
    session.scalar.assert_awaited_once()


@pytest.mark.anyio
async def test_click_through_reuses_public_roster(monkeypatch):
    session = AsyncMock()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=MagicMock())))
    game = {"status": "live", "players": [{"profile": "owner", "subject": True},
                                          {"profile": "guest", "subject": False}]}
    monkeypatch.setattr(live, "cache_get", AsyncMock(side_effect=[None, {"source": "owner"}, game]))
    result = await live.live_game("guest", request, session)
    assert [p["subject"] for p in result["players"]] == [False, True]
    assert game["players"][0]["subject"]
    session.scalar.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize("status,newer,public,expected", [
    ("idle", True, True, "live"),
    ("unavailable", True, True, "live"),
    ("idle", False, True, "idle"),
    ("idle", True, False, "idle"),
    ("private", True, True, "private"),
])
async def test_cached_miss_yields_only_to_newer_public_evidence(monkeypatch, status, newer, public, expected):
    session = AsyncMock()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=MagicMock())))
    roster = {"status": "live", "checked_at": 200 if newer else 50,
              "players": [{"profile": "owner", "subject": True},
                          {"profile": "guest" if public else None, "subject": False}]}
    cache = {
        "live-game:guest": {"status": status, "checked_at": 100},
        "live-profile:guest": {"source": "owner"},
        "live-game:owner": roster,
    }
    monkeypatch.setattr(live, "cache_get", AsyncMock(side_effect=lambda _, key: cache.get(key)))
    fetch = AsyncMock()
    monkeypatch.setattr(live.RiotClient, "get_active_game", fetch)
    result = await live.live_game("guest", request, session)
    assert result["status"] == expected
    if expected == "live":
        assert [p["subject"] for p in result["players"]] == [False, True]
    else:
        assert "players" not in result
    fetch.assert_not_awaited()
    session.scalar.assert_not_called()
