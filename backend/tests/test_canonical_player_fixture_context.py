"""Offline tests for canonical player/fixture context projection."""
import datetime as dt

import pytest

from app.engine.canonical_player_fixture_context import project_canonical_player_observations

UTC = dt.timezone.utc
KICKOFF = dt.datetime(2027, 1, 2, 20, tzinfo=UTC)
CUTOFF = KICKOFF - dt.timedelta(hours=3)
OBSERVED = CUTOFF - dt.timedelta(minutes=5)


def fixture():
    return {
        "sport": "SOC",
        "match_id": 77,
        "home_team_id": 10,
        "away_team_id": 20,
        "kickoff_at": KICKOFF,
        "provider_fixture_ids": {"api_football": "9001"},
    }


def player_rows():
    return [{
        "provider": "api_football",
        "sport": "SOC",
        "provider_player_id": "501",
        "canonical_player_id": 1501,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }]


def team_rows():
    return [
        {
            "provider": "api_football",
            "sport": "SOC",
            "provider_team_id": "101",
            "canonical_team_id": 10,
            "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
            "valid_to": None,
            "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
        },
        {
            "provider": "api_football",
            "sport": "SOC",
            "provider_team_id": "202",
            "canonical_team_id": 20,
            "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
            "valid_to": None,
            "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
        },
    ]


def affiliations():
    return [{
        "canonical_player_id": 1501,
        "sport": "SOC",
        "canonical_team_id": 10,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }]


def observation(**overrides):
    value = {
        "provider": "api_football",
        "sport": "SOC",
        "provider_fixture_id": "9001",
        "provider_player_id": "501",
        "provider_team_id": "101",
        "observed_at": OBSERVED,
        "provider_published_at": None,
        "observation_type": "lineup",
        "coverage_status": "complete",
        "source_record_id": "lineup-1",
    }
    value.update(overrides)
    return value


def project(rows, *, players=None, teams=None, affiliations_rows=None):
    fixture_data = fixture()
    for row in rows:
        provider = row.get("provider")
        if isinstance(provider, str) and provider != "api_football":
            fixture_data["provider_fixture_ids"][provider] = row.get("provider_fixture_id")
    return project_canonical_player_observations(
        fixture_data,
        rows,
        player_crosswalk_rows=player_rows() if players is None else players,
        team_crosswalk_rows=team_rows() if teams is None else teams,
        affiliation_rows=affiliations() if affiliations_rows is None else affiliations_rows,
        feature_cutoff=CUTOFF,
    )


def test_projects_verified_player_team_and_fixture_identity():
    result = project([observation()])
    assert result["status"] == "available"
    assert result["identity_policy"] == "exact_bitemporal_crosswalks_only"
    assert result["observations"][0]["canonical_player_id"] == 1501
    assert result["observations"][0]["canonical_team_id"] == 10
    assert result["observations"][0]["team_side"] == "home"


def test_missing_player_crosswalk_is_unresolved_and_excluded():
    result = project([observation()], players=[])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["player_identity_unresolved"]
    assert result["observations"] == []


def test_missing_team_crosswalk_is_unresolved_and_excluded():
    result = project([observation()], teams=[])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["team_identity_unresolved"]


def test_missing_affiliation_is_unresolved_and_excluded():
    result = project([observation()], affiliations_rows=[])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["player_affiliation_unresolved"]


def test_player_affiliation_must_match_observed_provider_team():
    wrong = [{
        "canonical_player_id": 1501,
        "sport": "SOC",
        "canonical_team_id": 20,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }]
    result = project([observation()], affiliations_rows=wrong)
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["affiliation_team_mismatch"]


def test_provider_fixture_id_must_match_exactly():
    result = project([observation(provider_fixture_id="9002")])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["fixture_unmapped"]


def test_observations_at_or_after_cutoff_are_excluded():
    result = project([observation(observed_at=CUTOFF)])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["observed_at_or_after_cutoff"]


def test_provider_publication_at_or_after_cutoff_is_excluded():
    result = project([observation(provider_published_at=CUTOFF)])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["published_at_or_after_cutoff"]


def test_player_from_other_team_in_fixture_is_not_accepted_by_affiliation():
    result = project([observation(provider_team_id="202")])
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["affiliation_team_mismatch"]


def test_team_not_in_fixture_is_rejected():
    external = [{
        "provider": "api_football",
        "sport": "SOC",
        "provider_team_id": "303",
        "canonical_team_id": 30,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }]
    result = project(
        [observation(provider_team_id="303")],
        teams=external,
        affiliations_rows=[{
            **affiliations()[0],
            "canonical_team_id": 30,
        }],
    )
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["team_not_in_fixture"]


def test_duplicate_player_observation_from_two_providers_is_retained_as_provisional():
    second = {
        **observation(),
        "provider": "other_provider",
        "provider_fixture_id": "fx-9",
        "provider_player_id": "p-5",
        "provider_team_id": "t-1",
        "source_record_id": "lineup-2",
    }
    result = project(
        [observation(source_record_id=None), {**second, "source_record_id": None}],
        players=player_rows() + [{
            **player_rows()[0],
            "provider": "other_provider",
            "provider_player_id": "p-5",
        }],
        teams=team_rows() + [{
            **team_rows()[0],
            "provider": "other_provider",
            "provider_team_id": "t-1",
        }],
    )
    assert result["status"] == "provisional"
    assert result["observations"][0]["status"] == "duplicate_cross_provider"
    assert len(result["observations"][0]["evidence"]) == 2


def test_conflicting_injury_facts_from_two_providers_are_conflict():
    second = {
        **observation(
            provider="other_provider",
            provider_fixture_id="fx-9",
            provider_player_id="p-5",
            provider_team_id="t-1",
            observation_type="injury",
            status_normalized="questionable",
            source_record_id="injury-2",
        ),
    }
    result = project(
        [observation(observation_type="injury", status_normalized="out"), second],
        players=player_rows() + [{
            **player_rows()[0],
            "provider": "other_provider",
            "provider_player_id": "p-5",
        }],
        teams=team_rows() + [{
            **team_rows()[0],
            "provider": "other_provider",
            "provider_team_id": "t-1",
        }],
    )
    assert result["status"] == "conflict"
    assert result["observations"][0]["status"] == "conflict"
    assert result["observations"][0]["reason"] == "cross_provider_fact_conflict"


def test_third_provider_fact_conflict_is_retained_without_overwriting_prior_duplicate():
    second = observation(
        provider="other_provider",
        provider_fixture_id="fx-9",
        provider_player_id="p-5",
        provider_team_id="t-1",
        observation_type="injury",
        status_normalized="out",
        source_record_id=None,
    )
    third = observation(
        provider="third_provider",
        provider_fixture_id="fx-10",
        provider_player_id="p-6",
        provider_team_id="t-2",
        observation_type="injury",
        status_normalized="questionable",
        source_record_id=None,
    )
    players = player_rows() + [
        {**player_rows()[0], "provider": "other_provider", "provider_player_id": "p-5"},
        {**player_rows()[0], "provider": "third_provider", "provider_player_id": "p-6"},
    ]
    teams = team_rows() + [
        {**team_rows()[0], "provider": "other_provider", "provider_team_id": "t-1"},
        {**team_rows()[0], "provider": "third_provider", "provider_team_id": "t-2"},
    ]
    result = project(
        [
            observation(observation_type="injury", status_normalized="out", source_record_id=None),
            second,
            third,
        ],
        players=players,
        teams=teams,
    )
    assert result["status"] == "conflict"
    assert result["observations"][0]["status"] == "conflict"
    assert len(result["observations"][0]["evidence"]) == 3


def test_conflicting_provider_team_resolution_is_not_silently_selected():
    overlapping = team_rows() + [{
        **team_rows()[0],
        "canonical_team_id": 20,
        "recorded_at": dt.datetime(2026, 2, 1, tzinfo=UTC),
    }]
    result = project([observation()], teams=overlapping)
    assert result["status"] == "unknown"
    assert result["rejection_reasons"] == ["team_identity_conflict"]


def test_partial_coverage_keeps_verified_identity_but_is_provisional():
    result = project([observation(coverage_status="partial")])
    assert result["status"] == "provisional"
    assert len(result["observations"]) == 1


def test_invalid_type_coverage_and_naive_timestamps_fail_closed():
    with pytest.raises(ValueError, match="unsupported observation_type"):
        project([observation(observation_type="unknown")])
    with pytest.raises(ValueError, match="unsupported coverage_status"):
        project([observation(coverage_status="empty_unknown")])
    with pytest.raises(ValueError, match="timezone-aware"):
        project([observation(observed_at=dt.datetime(2026, 12, 30, 10))])


def test_injury_status_is_normalized_and_preserved_as_a_typed_fact():
    result = project([observation(
        observation_type="injury",
        status_normalized="out",
    )])
    assert result["observations"][0]["facts"] == {"status_normalized": "out"}


def test_lineup_and_minutes_facts_are_type_checked():
    result = project([observation(
        observation_type="lineup",
        is_starter=True,
        minutes_played=75,
    )])
    assert result["observations"][0]["facts"] == {
        "is_starter": True,
        "minutes_played": 75,
    }
    with pytest.raises(ValueError, match="minutes_played"):
        project([observation(minutes_played=True)])
    with pytest.raises(ValueError, match="is_starter"):
        project([observation(is_starter="yes")])


def test_injury_status_is_required_and_uses_closed_vocabulary():
    with pytest.raises(ValueError, match="status_normalized"):
        project([observation(observation_type="injury")])
    with pytest.raises(ValueError, match="status_normalized"):
        project([observation(observation_type="injury", status_normalized="healthy")])


def test_cutoff_must_precede_kickoff():
    with pytest.raises(ValueError, match="strictly before kickoff"):
        project_canonical_player_observations(
            fixture(), [],
            player_crosswalk_rows=player_rows(),
            team_crosswalk_rows=team_rows(),
            affiliation_rows=affiliations(),
            feature_cutoff=KICKOFF,
        )
