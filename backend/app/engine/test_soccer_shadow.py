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
        away_xg=1.1, league_xg=1.3, home_multiplier=1.1, fixture_ids=(700, 701, 702),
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
    assert result["feature_snapshot"]["league_fixture_ids"] == [700, 701, 702]
    assert result["source_snapshot"]["home_team_fixture_ids"] == [100, 101, 102, 103, 104, 105]
    assert result["source_snapshot"]["away_team_fixture_ids"] == [200, 201, 202, 203, 204, 205]
    assert result["source_snapshot"]["home_team_observations"][0]["played_at"] < CUTOFF.isoformat()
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


def test_opt_in_shadow_wrapper_enriches_only_target_teams_before_cutoff(monkeypatch):
    calls = []
    summary = {"checked": 3, "complete": 2, "failed": 1, "provider": "api_football"}
    monkeypatch.setattr(
        soccer_shadow, "sync_fixture_stats",
        lambda db, **kwargs: (calls.append(kwargs) or summary),
    )
    monkeypatch.setattr(
        soccer_shadow, "generate_soccer_shadow_prediction",
        lambda db, match, **kwargs: {"match_id": match.id, **kwargs},
    )
    generated = CUTOFF + dt.timedelta(minutes=1)
    result = soccer_shadow.enrich_and_generate_soccer_shadow_prediction(
        object(), _match(), feature_cutoff=CUTOFF, predicted_at=generated,
        max_fixtures=8, api=object(),
    )

    assert result["match_id"] == 55
    assert result["enrichment_summary"] == summary
    assert calls[0]["league"] == "epl"
    assert calls[0]["season"] == 2026
    assert calls[0]["max_fixtures"] == 8
    assert calls[0]["before"] == CUTOFF
    assert calls[0]["team_ids"] == (1, 2)
    assert calls[0]["api"] is not None


def test_opt_in_shadow_wrapper_rejects_invalid_cutoff_before_provider_call(monkeypatch):
    calls = []
    monkeypatch.setattr(
        soccer_shadow, "sync_fixture_stats",
        lambda *args, **kwargs: calls.append(kwargs),
    )
    with pytest.raises(ValueError, match="pregame"):
        soccer_shadow.enrich_and_generate_soccer_shadow_prediction(
            object(), _match(), feature_cutoff=KICKOFF,
            predicted_at=KICKOFF - dt.timedelta(minutes=1),
        )
    assert calls == []


def test_opt_in_shadow_wrapper_rejects_invalid_batch_size_before_provider_call(monkeypatch):
    calls = []
    monkeypatch.setattr(
        soccer_shadow, "sync_fixture_stats",
        lambda *args, **kwargs: calls.append(kwargs),
    )
    with pytest.raises(ValueError, match="max_fixtures"):
        soccer_shadow.enrich_and_generate_soccer_shadow_prediction(
            object(), _match(), feature_cutoff=CUTOFF,
            predicted_at=CUTOFF + dt.timedelta(minutes=1), max_fixtures=True,
        )
    assert calls == []


def test_shadow_pipeline_rejects_live_match(monkeypatch):
    calls = []
    monkeypatch.setattr(soccer_shadow, "load_verified_league_xg", lambda *args: calls.append(args))
    match = _match()
    match.status = "live"
    with pytest.raises(ValueError, match="scheduled"):
        soccer_shadow.generate_soccer_shadow_prediction(
            object(), match, feature_cutoff=CUTOFF,
            predicted_at=CUTOFF + dt.timedelta(minutes=1),
        )
    assert calls == []
