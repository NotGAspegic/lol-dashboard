import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from api import v1
from fastapi import HTTPException


@asynccontextmanager
async def lock(*args, **kwargs):
    yield


@pytest.mark.anyio
async def test_import_only_known_participants_once(monkeypatch):
    redis = SimpleNamespace(lock=lock)
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=redis)))
    session = AsyncMock()
    session.scalar.side_effect = [None, 600000000, None, "tracked", None, None, None, 123, 900000000]
    job = {"task_id": "id", "status": "onboarding"}
    monkeypatch.setattr(v1, "cache_get", AsyncMock(side_effect=[
        None, {"region":"na1"}, job, None, None, None, None]))
    monkeypatch.setattr(v1, "cache_set", AsyncMock())
    monkeypatch.setattr(v1, "AsyncResult", MagicMock(return_value=SimpleNamespace(state="STARTED")))
    send = MagicMock(return_value=SimpleNamespace(id="id"))
    monkeypatch.setattr(v1.refresh_summoner, "apply_async", send)
    for _ in range(2):
        assert await v1.import_participant("live", req, "kr", session) == job
    assert await v1.import_participant("tracked", req, "na1", session) == {"status": "ready"}
    for player, code in (("unknown", 404), ("recorded", 409)):
        with pytest.raises(HTTPException) as exc:
            await v1.import_participant(player, req, "na1", session)
        assert exc.value.status_code == code
    send.assert_called_once_with(args=["live", "na1"], queue="priority_ingestion",
        kwargs={"count": 20, "queue": 420, "dispatch_queue": "priority_ingestion", "scheduled": True})


def test_progress_tracks_real_children(monkeypatch):
    backend = v1.celery_app.backend
    profile = MagicMock(state="SUCCESS", result={"fanout_task_id": "batch"})
    batch = MagicMock(state="SUCCESS", result={"dispatched_tasks": [{"task_id": "a"}, {"task_id": "b"}]})
    monkeypatch.setattr(v1, "AsyncResult", MagicMock(side_effect=[profile, batch]*3))
    ok = backend.encode({"status": "SUCCESS", "result": {"inserted": True}})
    read = MagicMock(side_effect=[[ok,None], [ok,ok]])
    monkeypatch.setattr(backend, "mget", read)
    assert v1._participant_progress("profile") == {"phase":"games", "finished":1, "total":2, "failed":0}
    assert v1._participant_progress("profile")["phase"] == "done"
    batch.result = {"reason": "storage_cutoff"}
    assert v1._participant_progress("profile")["phase"] == "storage"


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires isolated PostgreSQL")
def test_new_profile_and_ranked_dispatch(monkeypatch):
    from models.riot_dtos import SummonerDTO
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from worker.tasks import ingest, refresh
    sessions = sessionmaker(create_engine(os.environ["TEST_POSTGRES_URL"]))
    for module in (refresh, ingest):
        monkeypatch.setattr(module, "SyncSessionFactory", sessions)
    monkeypatch.setattr(refresh, "invalidate_profiles", MagicMock())
    riot = MagicMock()
    client = riot.return_value.__aenter__.return_value
    client.get_summoner_by_puuid = AsyncMock(return_value=SummonerDTO(
        puuid="new-player", profileIconId=123, summonerLevel=90))
    client.get_account_by_puuid = AsyncMock(return_value=SimpleNamespace(gameName="New", tagLine="NA1"))
    client.get_ranked_entries_by_puuid = AsyncMock(return_value=[])
    client.get_match_ids = AsyncMock(return_value=["NA1_901", "NA1_902", "NA1_901"])
    monkeypatch.setattr(refresh, "RiotClient", riot)
    monkeypatch.setattr(ingest, "RiotClient", riot)
    enqueue = MagicMock(return_value=SimpleNamespace(id="batch"))
    match = MagicMock(return_value=SimpleNamespace(id="match"))
    monkeypatch.setattr(refresh.ingest_summoner_matches, "apply_async", enqueue)
    monkeypatch.setattr(ingest.ingest_match, "apply_async", match)
    refresh.refresh_summoner.run("new-player", "na1", dispatch_queue="priority_ingestion", scheduled=True)
    job = enqueue.call_args.kwargs
    ingest.ingest_summoner_matches.run(*job["args"], **job["kwargs"])
    client.get_match_ids.assert_awaited_once_with(puuid="new-player", region="na1", count=20, queue=420)
    assert match.call_count == 2 and match.call_args.kwargs["queue"] == "priority_ingestion"
    with sessions() as session:
        player = session.get(v1.Summoner, "new-player")
        assert player.game_name == "New" and player.match_history_cursor == "NA1_901"
