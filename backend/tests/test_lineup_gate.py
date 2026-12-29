"""NFL/NHL picks require explicit fresh starter confirmation."""
import datetime as dt
import tests._shims  # noqa: F401

from app.engine.pipeline import Data


def make_data():
    return Data(object(), clients={"af": object(), "od": object(), "om": object()})


def test_nfl_requires_confirmed_quarterbacks_for_both_teams(monkeypatch):
    status = {
        "confirmed": True,
        "home_qb": "QB Home",
        "away_qb": "QB Away",
        "source": "verified_lineup_feed",
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    monkeypatch.setattr("app.cache.get_json", lambda key: status if key == "lineups:match:10" else None)
    assert make_data().qb_ok("NFL", 10)


def test_nhl_requires_confirmed_goalies_not_generic_injury_records(monkeypatch):
    status = {
        "confirmed": True,
        "home_goalie": "Goalie Home",
        "away_goalie": "Goalie Away",
        "source": "verified_lineup_feed",
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    monkeypatch.setattr("app.cache.get_json", lambda key: status)
    assert make_data().qb_ok("NHL", 11)


def test_missing_or_partial_lineup_blocks_nfl_and_nhl(monkeypatch):
    monkeypatch.setattr("app.cache.get_json", lambda key: {
        "confirmed": True,
        "home_qb": "QB Home",
        "source": "verified_lineup_feed",
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    })
    data = make_data()
    assert not data.qb_ok("NFL", 12)
    assert not data.qb_ok("NHL", 12)


def test_stale_or_future_lineup_is_rejected(monkeypatch):
    stale = {
        "confirmed": True,
        "home_qb": "QB Home",
        "away_qb": "QB Away",
        "source": "verified_lineup_feed",
        "fetched_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=13)).isoformat(),
    }
    monkeypatch.setattr("app.cache.get_json", lambda key: stale)
    assert not make_data().qb_ok("NFL", 13)


def test_other_sports_do_not_require_qb_goalie_gate():
    assert make_data().qb_ok("NBA", 14)
    assert make_data().qb_ok("SOC", 15)
