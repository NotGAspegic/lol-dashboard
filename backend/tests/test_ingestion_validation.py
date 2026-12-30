"""Exercise ingestion boundary cases without contacting Riot or a live database."""

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from models.riot_dtos import validate_timeline_payload
from riot.client import RiotClient, RiotPayloadError
from scripts.bootstrap_production_db import ensure_timeline_hypertable
from sqlalchemy.exc import ProgrammingError


def test_timeline_normalizes_both_shapes_without_editing_input():
    stats = {
        "currentGold": 120,
        "totalGold": 600,
        "xp": 80,
        "level": 1,
        "minionsKilled": 3,
        "jungleMinionsKilled": 0,
        "position": {"x": 44, "y": 27},
    }
    player = {**stats, "participantId": 2}
    frames = [
        {"timestamp": 0, "participantFrames": {"2": stats}},
        {"timestamp": 60000, "participantFrames": [player]},
    ]
    data = validate_timeline_payload({"info": {"frames": frames}})
    assert data["frames"] == [
        {"timestamp": 0, "participantFrames": [player]},
        {"timestamp": 60000, "participantFrames": [player]},
    ]
    assert "participantId" not in stats


@pytest.mark.parametrize("bad_frame", [False, {}, {"timestamp": 0, "participantFrames": [42]}])
def test_bad_timeline_frames_are_rejected(bad_frame):
    with pytest.raises(TypeError, match="frame"):
        validate_timeline_payload({"info": {"frames": [bad_frame]}})


@pytest.mark.anyio
async def test_unexpected_json_preserves_riot_error_handling():
    request = httpx.Request("GET", "https://example.invalid")
    async with RiotClient("test", rate_limiter=MagicMock()) as client:
        client._get_with_rate_limit = AsyncMock(
            side_effect=[
                httpx.Response(200, request=request, json=[]),
                httpx.Response(200, request=request, json=[]),
                httpx.Response(200, request=request, json={}),
            ]
        )
        with pytest.raises(RiotPayloadError):
            await client.get_match("NA1_10", "na1")
        with pytest.raises(RiotPayloadError):
            await client.get_timeline("NA1_10", "na1")
        with pytest.raises(RiotPayloadError):
            await client.get_ranked_entries_by_puuid("player", "na1")


@pytest.mark.parametrize("sqlstate", ["42883", "42501"])
def test_hypertable_fallback_only_for_unsupported_function(sqlstate):
    connection = MagicMock()
    check = MagicMock()
    check.scalar.return_value = False

    class DatabaseError(Exception):
        pgcode = sqlstate

    cause = DatabaseError("test database error")
    failure = ProgrammingError("statement", {}, cause)
    connection.execute.side_effect = [check, failure, MagicMock()]
    if sqlstate == "42883":
        ensure_timeline_hypertable(connection)
        assert connection.execute.call_count == 3
        assert "by_range" not in str(connection.execute.call_args.args[0])
    else:
        with pytest.raises(ProgrammingError) as raised:
            ensure_timeline_hypertable(connection)
        assert raised.value is failure
        assert connection.execute.call_count == 2
    connection.begin_nested.return_value.__exit__.assert_called_once()
