import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from api.profile_history import ENCOUNTERS, HISTORY, profile_history
from models.db import Match, MatchParticipant, Summoner
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session


@pytest.mark.anyio
async def test_history_cache_avoids_queries():
    cache = AsyncMock()
    cache.get.return_value = '{"games": [], "peers": []}'
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(redis=cache)))
    session = AsyncMock()
    assert await profile_history("hero", request, session) == {"games": [], "peers": []}
    session.execute.assert_not_awaited()


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES_URL"), reason="requires isolated PostgreSQL")
def test_history_and_peer_perspective():
    engine = create_engine(os.environ["TEST_POSTGRES_URL"])
    with Session(engine) as session:
        session.add(Summoner(puuid="friend", profileIconId=1, summonerLevel=10,
                             game_name="Friend", tag_line="EU", region="euw1"))
        for game in range(1, 7):
            session.add(Match(gameId=game, gameStartTimestamp=game*1000, gameVersion="16.24.17.2",
                              gameDuration=1200, queueId=420 if game < 6 else 440,
                              riot_match_id=f"NA1_{game}"))
            session.flush()
            side = 100 if game < 3 else 200
            for name, team in [("hero", 100), ("friend", side), ("rival", 200), (f"extra{game}", 100)]:
                session.add(MatchParticipant(
                    gameId=game, puuid=name, championId=game, teamId=team, kills=2, deaths=0,
                    assists=3, totalDamageDealtToChampions=200, goldEarned=4000, visionScore=10,
                    win=(team==100)==(game in (1, 2, 4)), individualPosition="TOP",
                    teamPosition="JUNGLE", challenges={"cs_per_min": 7.828}, perks={},
                ))
        session.flush()
        args = {"player": "hero"}
        games = session.execute(text(HISTORY), args).mappings().all()
        assert [row["gameId"] for row in games] == [5,4,3,2,1]
        assert games[0]["individualPosition"] == "JUNGLE"
        assert games[0]["patch"] == "16.24"
        assert games[0]["cs_per_min"] == 7.83
        peers = session.execute(text(ENCOUNTERS), args).mappings().all()
        assert [(p["puuid"], p["ally"], p["games"], p["wins"], p["latest"]) for p in peers] == [
            ("friend", True, 2, 2, 2), ("rival", False, 5, 3, 5), ("friend", False, 3, 1, 5)]
        assert peers[0]["region"] == "euw1" and peers[0]["game_name"] == "Friend"
        assert peers[1]["region"] == "na1" and peers[1]["game_name"] is None
    engine.dispose()
