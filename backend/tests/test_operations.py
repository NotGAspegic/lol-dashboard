import asyncio
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import main
import pytest
from api import admin
from models.db import Summoner
from models.riot_dtos import SummonerDTO
from pydantic import SecretStr
from redis.exceptions import RedisError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from utils import cache
from utils.operations import OPS
from worker.tasks import ingest, refresh


@pytest.mark.anyio
async def test_admin_requires_server_token_and_never_uses_query(monkeypatch, tmp_path):
    token = "private-test-value-for-api-only-" + "x" * 24
    monkeypatch.setattr(admin.settings, "farsight_admin_token", None)
    monkeypatch.setattr(admin.settings, "environment", "production")
    local = tmp_path / "admin.token"
    local.write_text(token)
    local.chmod(0o600)
    monkeypatch.setenv("FARSIGHT_LOCAL_ADMIN_FILE", str(local))
    stats = AsyncMock(return_value={"players": 12})
    monkeypatch.setattr(admin, "database_stats", stats)
    monkeypatch.setattr(admin, "redis_stats", AsyncMock(side_effect=RedisError("redacted")))
    monkeypatch.setattr(main.app.state, "redis", AsyncMock(), raising=False)
    headers = {"Authorization": "Bearer " + token}
    url = "/api/v1/admin/overview"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=main.app), base_url="http://test"
    ) as api:
        assert (await api.get(url, headers=headers)).status_code == 404
        monkeypatch.setattr(admin.settings, "farsight_admin_token", SecretStr(token))
        for path in (url, "/metrics"):
            assert (await api.get(path)).status_code == 401
            assert (
                await api.get(path, headers={"Authorization": "Bearer invalid"})
            ).status_code == 401
        assert (await api.get(url, params={"token": "untrusted"})).status_code == 401
        stats.assert_not_called()
        ok = await api.get(url, headers=headers)
        assert ok.status_code == 200 and "no-store" in ok.headers["cache-control"]
        assert ok.json()["database"]["players"] == 12 and ok.json()["redis"] is None
        assert token not in ok.text and "redacted" not in ok.text
        assert (await api.get("/metrics", headers=headers)).status_code == 200
        assert url not in main.app.openapi()["paths"]
        monkeypatch.setattr(admin.settings, "farsight_admin_token", None)
        monkeypatch.setattr(admin.settings, "environment", "development")
        assert (await api.get(url, headers=headers)).status_code == 200
        local.chmod(0o644)
        assert (await api.get(url, headers=headers)).status_code == 404


@pytest.mark.anyio
async def test_collapsed_cache_reads_and_recovery(monkeypatch):
    values = {}

    async def read(redis, key):
        return values.get(key)

    async def save(redis, key, value, ttl):
        values[key] = value

    monkeypatch.setattr(cache, "cache_get", read)
    monkeypatch.setattr(cache, "cache_set", save)
    runs = 0

    async def load():
        nonlocal runs
        runs += 1
        await asyncio.sleep(0.01)
        return []

    results = await asyncio.gather(
        *[cache.cached_read(None, "shared", 10, load) for _ in range(10)]
    )
    assert runs == 1 and results == [[]] * 10
    with pytest.raises(ValueError):
        await cache.cached_read(None, "other", 10, AsyncMock(side_effect=ValueError()))
    assert await cache.cached_read(None, "other", 10, load) == []
    assert runs == 2


def test_scheduler_limits_checks_and_leases(monkeypatch):
    factory, client, dispatch = MagicMock(), MagicMock(), MagicMock()
    session = factory.return_value.__enter__.return_value
    session.scalar.return_value = 729_000_000
    session.execute.return_value.all.return_value = [(str(i), "na1") for i in range(20)]
    monkeypatch.setattr(refresh, "SyncSessionFactory", factory)
    monkeypatch.setattr(refresh, "connection", lambda: client)
    monkeypatch.setattr(refresh, "report", MagicMock())
    monkeypatch.setattr(refresh.refresh_summoner, "apply_async", dispatch)
    monkeypatch.setattr(refresh.settings, "auto_refresh_batch", 3)
    client.llen.return_value = 0
    client.get.return_value = None
    client.set.side_effect = lambda key, *a, **kw: key != OPS + "lease:0"
    tick = refresh.refresh_all_tracked_summoners.run
    assert tick()["dispatched"] == 3
    assert [c.kwargs["args"][0] for c in dispatch.call_args_list] == ["1", "2", "3"]
    client.setex.assert_called_once_with(OPS + "cursor", 86400, "3")
    assert all(c.kwargs["queue"] == "ingestion" for c in dispatch.call_args_list)
    client.llen.return_value = 6
    assert tick()["reason"] == "backlog"
    client.get.return_value = "403"
    assert tick()["reason"] == "riot_denied"
    monkeypatch.setattr(refresh.settings, "auto_refresh_enabled", False)
    assert tick()["reason"] == "disabled"
    client.set.side_effect = None
    client.set.return_value = False
    assert tick()["reason"] == "duplicate_tick"
    assert dispatch.call_count == 3


def test_automatic_match_window_and_queued_cutoff(monkeypatch):
    factory, riot = MagicMock(), MagicMock()
    session = factory.return_value.__enter__.return_value
    session.scalar.side_effect = [500_000_000, 1700000000000, 900_000_000]
    monkeypatch.setattr(ingest, "SyncSessionFactory", factory)
    monkeypatch.setattr(ingest, "RiotClient", riot)
    fetch = AsyncMock(return_value=[])
    riot.return_value.__aenter__.return_value.get_match_ids = fetch
    ingest.ingest_summoner_matches.run("one", "kr", automatic=True, scheduled=True)
    fetch.assert_awaited_once_with(
        puuid="one", region="kr", queue=420, count=20, start_time=1699992800
    )
    assert riot.call_args.kwargs["background"]
    send = MagicMock()
    monkeypatch.setattr(ingest, "store_match", send)
    assert ingest.ingest_match.run("KR_123", "kr")["reason"] == "storage_cutoff"
    send.assert_not_called()


def test_expired_quota_and_hourly_counters():
    assert admin.usage(["100", "101", "1100"], 1100, 1000, 20, 4)["used"] == 2
    data = admin.activity(
        [{}] * 22 + [{"success": "2", "matches": "1"}, {"success": "3", "retry": "1"}], 123
    )
    assert data["totals"]["success"] == 5 and data["totals"]["matches"] == 1
    assert data["hourly"][0]["at"] == 100 * 3600
    assert data["hourly"][-1]["at"] == 123 * 3600


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires isolated PostgreSQL")
def test_rolling_refresh_keeps_players_and_sleeps_when_idle(monkeypatch):
    """Run the same queue chain as Beat on real tables inside a rollback-only transaction."""
    engine = create_engine(os.environ["TEST_POSTGRES_URL"])
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            sessions = sessionmaker(bind=conn, join_transaction_mode="create_savepoint")
            for module in (refresh, ingest):
                monkeypatch.setattr(module, "SyncSessionFactory", sessions)
            monkeypatch.setattr(refresh.settings, "auto_refresh_enabled", True)
            monkeypatch.setattr(refresh.settings, "auto_refresh_hours", 6)
            monkeypatch.setattr(refresh.settings, "auto_refresh_batch", 1)
            monkeypatch.setattr(refresh, "invalidate_profiles", MagicMock())
            monkeypatch.setattr(refresh, "report", MagicMock())
            client = MagicMock()
            client.llen.return_value = 0
            client.get.return_value = None
            monkeypatch.setattr(refresh, "connection", lambda: client)
            now = datetime.now(UTC)
            conn.exec_driver_sql(
                "CREATE TEMP TABLE summoners (LIKE public.summoners INCLUDING ALL) ON COMMIT DROP"
            )
            with sessions.begin() as s:
                for key, hours in [("due", 7), ("current", 2)]:
                    s.add(
                        Summoner(
                            puuid=key,
                            region="na1",
                            profileIconId=8,
                            summonerLevel=90,
                            last_updated=now - timedelta(hours=hours),
                        )
                    )
            dispatch = MagicMock()
            fanout = MagicMock()
            monkeypatch.setattr(refresh.refresh_summoner, "apply_async", dispatch)
            monkeypatch.setattr(ingest.ingest_summoner_matches, "apply_async", fanout)
            fake = MagicMock()
            for module in (ingest, refresh):
                monkeypatch.setattr(module, "RiotClient", fake)
            riot = fake.return_value.__aenter__.return_value
            riot.get_summoner_by_puuid = AsyncMock(
                return_value=SummonerDTO(puuid="due", profileIconId=1, summonerLevel=91)
            )
            riot.get_account_by_puuid = AsyncMock(
                return_value=SimpleNamespace(gameName="Due", tagLine="NA1")
            )
            riot.get_ranked_entries_by_puuid = AsyncMock(return_value=[])
            riot.get_match_ids = AsyncMock(return_value=[])
            tick = refresh.refresh_all_tracked_summoners.run
            assert tick()["dispatched"] == 1
            job = dispatch.call_args.kwargs
            assert job["args"] == ["due", "na1"]
            refresh.refresh_summoner.run(*job["args"], **job["kwargs"])
            job = fanout.call_args.kwargs
            assert job["kwargs"]["automatic"] and job["queue"] == "ingestion"
            ingest.ingest_summoner_matches.run(*job["args"], **job["kwargs"])
            riot.get_match_ids.assert_awaited_once_with(
                puuid="due", region="na1", queue=420, count=5
            )
            assert tick()["reason"] == "idle"
            assert client.setex.call_args.args[1:] == (900, "idle")
            with sessions() as s:
                assert s.get(Summoner, "due").summonerLevel == 91
                assert s.get(Summoner, "current").summonerLevel == 90
            client.get.side_effect = [None, "idle"]
            monkeypatch.setattr(
                refresh, "SyncSessionFactory", MagicMock(side_effect=AssertionError)
            )
            assert tick()["reason"] == "idle"
        finally:
            transaction.rollback()
