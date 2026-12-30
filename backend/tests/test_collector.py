from unittest.mock import AsyncMock, MagicMock, call

import collector
import pytest


@pytest.mark.parametrize("args", [
    ["--regions", "na,bad"], ["--tiers", "invalid"], ["--games", "0"],
    ["--minutes", "-1"], ["--max-mb", "-1"], ["--rounds", "-1"],
])
def test_invalid_options(args):
    with pytest.raises(SystemExit):
        collector.options(args)


@pytest.fixture
def local(monkeypatch, tmp_path):
    control = tmp_path / "control"
    control.write_text("run")
    monkeypatch.setattr(collector, "CONTROL", control)
    factory = MagicMock()
    session = factory.return_value.__enter__.return_value
    session.scalar.return_value = 12000000
    session.scalars.return_value = ["known"]
    monkeypatch.setattr(collector, "SyncSessionFactory", factory)
    monkeypatch.setattr(collector, "discover", AsyncMock(return_value=["known", "fresh"]))
    monkeypatch.setattr(collector, "import_player", MagicMock(return_value=("name#tag", 2)))
    monkeypatch.setattr(collector.time, "sleep", MagicMock())
    return session


def test_rotation_and_deduplication(local):
    collector.run(collector.options(["--rounds", "2", "--tiers", "gold,silver"]))
    assert collector.discover.await_args_list == [
        call("na1", "GOLD"), call("euw1", "SILVER"), call("kr", "GOLD"),
        call("na1", "SILVER"), call("euw1", "GOLD"), call("kr", "SILVER"),
    ]
    assert collector.import_player.call_args_list == [
        call("fresh", region, 5) for region in ["na1", "euw1", "kr"] * 2
    ]
    collector.time.sleep.assert_not_called()


def test_optional_rest(local):
    collector.run(collector.options(["--rounds", "2", "--minutes", "1"]))
    collector.time.sleep.assert_called_once_with(60)


def test_collector_retries_transport_errors_but_surfaces_code_errors(local):
    collector.discover.side_effect = [TimeoutError(), RuntimeError("unexpected failure")]
    with pytest.raises(RuntimeError, match="unexpected failure"):
        collector.run(collector.options(["--rounds", "2", "--regions", "na"]))
    collector.time.sleep.assert_called_once_with(60)
    collector.import_player.assert_not_called()


def test_default_cutoff(local):
    local.scalar.return_value = 900_000_000
    with pytest.raises(SystemExit, match="Storage threshold"):
        collector.run(collector.options([]))
    collector.discover.assert_not_called()
    local.scalar.return_value = 899_999_999
    collector.run(collector.options(["--rounds", "1", "--regions", "na"]))
    collector.import_player.assert_called_once()


def test_storage_stop_before_discovery(local):
    with pytest.raises(SystemExit, match="Storage threshold"):
        collector.run(collector.options(["--max-mb", "12"]))
    collector.discover.assert_not_called()


def test_pause_and_expired_key(local):
    collector.CONTROL.write_text("pause")
    collector.time.sleep.side_effect = lambda _: collector.CONTROL.write_text("resume")
    collector.discover.side_effect = collector.httpx.HTTPStatusError(
        "expired", request=MagicMock(), response=collector.httpx.Response(403)
    )
    with pytest.raises(SystemExit, match="Riot denied"):
        collector.run(collector.options([]))
    collector.time.sleep.assert_called_once_with(2)
    collector.import_player.assert_not_called()
