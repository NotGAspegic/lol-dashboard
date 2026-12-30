from unittest.mock import AsyncMock, MagicMock

from worker.tasks import ingest, refresh


def test_scheduled_refresh_cutoff(monkeypatch):
    redis = MagicMock()
    redis.get.return_value = None
    redis.llen.return_value = 0
    monkeypatch.setattr(refresh, "connection", lambda: redis)
    monkeypatch.setattr(refresh, "report", MagicMock())
    factory = MagicMock()
    session = factory.return_value.__enter__.return_value
    monkeypatch.setattr(refresh, "SyncSessionFactory", factory)
    send = MagicMock()
    monkeypatch.setattr(refresh.refresh_summoner, "apply_async", send)
    session.scalar.return_value = 899_999_999
    session.execute.return_value.all.return_value = [("player", "na1")]
    assert refresh.refresh_all_tracked_summoners.run()["dispatched"] == 1
    assert send.call_args.kwargs["kwargs"] == {"scheduled": True}
    assert send.call_args.kwargs["queue"] == "ingestion"

    session.scalar.return_value = 900_000_000
    assert refresh.refresh_all_tracked_summoners.run()["dispatched"] == 0
    send.assert_called_once()
    client = MagicMock()
    monkeypatch.setattr(refresh, "RiotClient", client)
    result = refresh.refresh_summoner.run("player", "na1", scheduled=True)
    assert result["reason"] == "storage_cutoff"
    client.assert_not_called()


def test_queued_match_batch_at_cutoff_keeps_cursor(monkeypatch):
    factory = MagicMock()
    session = factory.return_value.__enter__.return_value
    session.scalar.return_value = 900_000_001
    session.scalars.return_value.all.return_value = []
    monkeypatch.setattr(ingest, "SyncSessionFactory", factory)
    client = MagicMock()
    client.return_value.__aenter__.return_value.get_match_ids = AsyncMock(return_value=["NA1_101"])
    monkeypatch.setattr(ingest, "RiotClient", client)
    send = MagicMock()
    monkeypatch.setattr(ingest.ingest_match, "apply_async", send)
    result = ingest.ingest_summoner_matches.run("player", "na1", scheduled=True)
    assert result["reason"] == "storage_cutoff"
    assert not result["cursor_updated"]
    send.assert_not_called()
    session.execute.assert_not_called()
    session.commit.assert_not_called()
