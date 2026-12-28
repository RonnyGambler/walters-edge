import datetime as dt
from types import SimpleNamespace

import pytest

from app.engine import soccer_shadow
from app.engine.soccer_xg import XGObservation
from app.engine.soccer_xg_data import LeagueXGBaseline


UTC = dt.timezone.utc
CUTOFF = dt.datetime(2026, 12, 1, 12, tzinfo=UTC)
KICKOFF = CUTOFF + dt.timedelta(hours=4)


def _rows(team_id, opponent_id):
    return [
        XGObservation(team_id, opponent_id * 100 + i, CUTOFF - dt.timedelta(days=10 + i),
                      1.7 if team_id == 1 else 0.9,
                      0.9 if team_id == 1 else 1.7)
        for i in range(6)
    ]


def _match():
    return SimpleNamespace(
        id=55, sport="SOC", status="scheduled", league="epl",
        home_id=1, away_id=2, kickoff=KICKOFF,
    )


def test_shadow_pipeline_uses_explicit_pregame_cutoff_and_records_provenance(monkeypatch):
    baseline = LeagueXGBaseline(
        league="epl", as_of=CUTOFF, fixtures=45, home_xg=1.5,
        away_xg=1.1, league_xg=1.3, home_multiplier=1.1,
    )
    calls = []
    monkeypatch.setattr(soccer_shadow, "load_verified_league_xg",
                        lambda db, league, cutoff: (calls.append(("league", cutoff)) or baseline))
    monkeypatch.setattr(soccer_shadow, "load_verified_team_xg",
                        lambda db, team_id, cutoff, limit: (calls.append((team_id, cutoff)) or
                                                            _rows(team_id, 2 if team_id == 1 else 1)))
    monkeypatch.setattr(soccer_shadow, "record_shadow_prediction",
                        lambda db, **kwargs: kwargs)

    result = soccer_shadow.generate_soccer_shadow_prediction(
        object(), _match(), feature_cutoff=CUTOFF,
        predicted_at=CUTOFF + dt.timedelta(minutes=1),
    )

    assert result["match_id"] == 55
    assert result["market"] == "1x2"
    assert result["engine_version"] == soccer_shadow.ENGINE_VERSION
    assert result["prediction"]["home_win"] > result["prediction"]["away_win"]
    assert result["feature_cutoff"] == CUTOFF
    assert result["source_snapshot"]["provider"] == "api_football"
    assert all(call[1] == CUTOFF for call in calls)


def test_shadow_pipeline_abstains_without_verified_league_baseline(monkeypatch):
    monkeypatch.setattr(soccer_shadow, "load_verified_league_xg", lambda *args: None)
    result = soccer_shadow.generate_soccer_shadow_prediction(
        object(), _match(), feature_cutoff=CUTOFF,
        predicted_at=CUTOFF + dt.timedelta(minutes=1),
    )
    assert result is None


@pytest.mark.parametrize("cutoff,predicted", [
    (KICKOFF, KICKOFF - dt.timedelta(minutes=1)),
    (CUTOFF, KICKOFF),
    (CUTOFF + dt.timedelta(minutes=2), CUTOFF + dt.timedelta(minutes=1)),
])
def test_shadow_pipeline_rejects_non_pregame_or_misordered_timestamps(cutoff, predicted):
    with pytest.raises(ValueError, match="pregame"):
        soccer_shadow.generate_soccer_shadow_prediction(
            object(), _match(), feature_cutoff=cutoff, predicted_at=predicted,
        )
