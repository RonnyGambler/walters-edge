from datetime import datetime, timedelta, timezone

import pytest

from app.engine.shadow_engine_registry import get_shadow_engine
from app.engine.soccer_xg import MODEL_VERSION as SOC_XG_MODEL_VERSION, SoccerXGEngine, XGObservation
from app.engine.soccer_score_model import MODEL_VERSION as SOC_SCORE_VERSION
from app.engine.soccer_walkforward import SoccerWalkForwardReport


def test_registry_returns_distinct_sport_engines_and_versions():
    nba = get_shadow_engine("nba")
    soccer = get_shadow_engine("SOC")
    assert nba.sport == "NBA"
    assert soccer.sport == "SOC"
    assert nba.version != soccer.version


def test_soccer_registry_version_matches_walkforward_provenance():
    engine = get_shadow_engine("SOC")
    assert engine.version == SoccerWalkForwardReport.__dataclass_fields__["engine_version"].default
    assert engine.version == f"{SOC_XG_MODEL_VERSION}+{SOC_SCORE_VERSION}"


def test_unknown_sport_fails_closed():
    for value in ("NFL", "", None, 1):
        with pytest.raises(ValueError):
            get_shadow_engine(value)


def test_nba_registry_routes_only_efficiency_projection():
    engine = get_shadow_engine("NBA")
    result = engine.project(
        home_off_rating=115.0, home_def_rating=110.0,
        away_off_rating=110.0, away_def_rating=115.0,
        home_pace=99.0, away_pace=101.0, league_off_rating=112.0,
    )
    assert result.sport == "NBA"
    assert result.projection.model_version == engine.version


def test_soccer_registry_builds_scoreline_from_asof_xg_ratings():
    cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
    observations = []
    for fixture_id in range(1, 7):
        played = cutoff - timedelta(days=fixture_id * 3)
        observations.extend((
            XGObservation(10, fixture_id, played, 1.8, 0.8),
            XGObservation(20, fixture_id, played, 0.9, 1.6),
        ))
    ratings = SoccerXGEngine(min_matches=5).fit(
        observations, as_of=cutoff, league_xg=1.35
    )
    result = get_shadow_engine("SOC").project(
        ratings=ratings, home_id=10, away_id=20
    )
    assert result.sport == "SOC"
    assert result.projection.model_version == "soccer-poisson-xg-v1"
    assert result.projection.home_win + result.projection.draw + result.projection.away_win == pytest.approx(1.0)


def test_soccer_registry_rejects_missing_team_history():
    cutoff = datetime(2026, 12, 1, tzinfo=timezone.utc)
    ratings = SoccerXGEngine().fit([], as_of=cutoff, league_xg=1.35)
    with pytest.raises(ValueError):
        get_shadow_engine("SOC").project(ratings=ratings, home_id=10, away_id=20)
