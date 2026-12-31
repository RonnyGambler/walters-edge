import datetime as dt
from types import SimpleNamespace

from app.engine.soccer_analysis_evidence import (
    build_soccer_analysis_evidence,
    build_soccer_coverage_evidence,
    build_soccer_identity_evidence,
)


def match(**overrides):
    value = dict(
        id=101, sport="SOC", league="EPL", fixture_id=777,
        ext_id="af-777", home_id=11, away_id=22, kickoff="2027-01-02T15:00:00Z",
    )
    value.update(overrides)
    return SimpleNamespace(**value)


def teams():
    return (
        SimpleNamespace(id=11, sport="SOC", api_id=501),
        SimpleNamespace(id=22, sport="SOC", api_id=502),
    )


def test_identity_requires_exact_canonical_fixture_and_unique_local_match():
    home, away = teams()
    result = build_soccer_identity_evidence(
        match(), home_team=home, away_team=away, fixture_match_ids=[101]
    )
    assert result["identity_status"] == "verified"
    assert result["provider_ids"][0] == {
        "provider": "api_football", "entity": "fixture", "id": "777"
    }


def test_identity_rejects_ext_id_fixture_mismatch_and_duplicate_crosswalk():
    home, away = teams()
    mismatch = build_soccer_identity_evidence(
        match(ext_id="af-778"), home_team=home, away_team=away,
        fixture_match_ids=[101],
    )
    duplicate = build_soccer_identity_evidence(
        match(), home_team=home, away_team=away, fixture_match_ids=[101, 102],
    )
    assert mismatch["identity_status"] == "conflict"
    assert duplicate["identity_status"] == "conflict"


def test_identity_does_not_verify_missing_or_inconsistent_team_provider_ids():
    home, away = teams()
    missing = build_soccer_identity_evidence(
        match(), home_team=home, away_team=away, fixture_match_ids=None,
    )
    bad_away = SimpleNamespace(id=22, sport="SOC", api_id=501)
    collision = build_soccer_identity_evidence(
        match(), home_team=home, away_team=bad_away, fixture_match_ids=[101],
    )
    assert missing["identity_status"] == "unresolved"
    assert collision["identity_status"] == "unresolved"


def shadow():
    return {
        "feature_cutoff": dt.datetime(2026, 12, 30, 10, tzinfo=dt.timezone.utc),
        "predicted_at": dt.datetime(2026, 12, 30, 12, tzinfo=dt.timezone.utc),
        "feature_snapshot": {"league_fixture_ids": [5, 6]},
        "source_snapshot": {
            "home_team_fixture_ids": [1, 2],
            "away_team_fixture_ids": [3, 4],
        },
    }


def sync(fixture_id, status="complete", omitted=False):
    return SimpleNamespace(
        fixture_id=fixture_id, provider="api_football", match_id=fixture_id + 1000,
        status=status, provider_omitted=omitted,
        updated_at=dt.datetime(2026, 12, 30, 9, tzinfo=dt.timezone.utc),
        last_success_at=(
            dt.datetime(2026, 12, 30, 9, tzinfo=dt.timezone.utc)
            if status == "complete" else None
        ),
    )


def test_coverage_requires_every_fixture_sync_state_and_minimum_counts():
    value = build_soccer_coverage_evidence(
        shadow(),
        sync_states=[sync(i) for i in range(1, 7)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2,
        min_league_fixtures=2,
    )
    assert value["overall_status"] == "complete"
    assert {item["status"] for item in value["domains"]} == {"complete"}


def test_coverage_missing_state_is_unknown_not_complete():
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=[sync(i) for i in range(1, 6)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["overall_status"] == "unknown"
    assert value["domains"][2]["status"] == "unknown"


def test_coverage_provider_omission_is_partial_and_failed_sync_is_failed():
    partial = build_soccer_coverage_evidence(
        shadow(),
        sync_states=[sync(i, "provider_omitted", True) if i == 1 else sync(i)
                     for i in range(1, 7)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    failed = build_soccer_coverage_evidence(
        shadow(),
        sync_states=[sync(i, "failed", False) if i == 1 else sync(i)
                     for i in range(1, 7)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert partial["domains"][0]["status"] == "partial"
    assert failed["domains"][0]["status"] == "failed"


def test_coverage_rejects_duplicate_fixture_ids_and_marks_insufficient_history():
    duplicate = shadow()
    duplicate["source_snapshot"]["home_team_fixture_ids"] = [1, 1]
    value = build_soccer_coverage_evidence(
        duplicate, sync_states=[sync(i) for i in range(1, 7)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["domains"][0]["status"] == "failed"
    assert value["domains"][1]["status"] == "complete"

    sparse = shadow()
    sparse["source_snapshot"]["home_team_fixture_ids"] = [1]
    value = build_soccer_coverage_evidence(
        sparse, sync_states=[sync(i) for i in range(1, 7)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["domains"][0]["status"] == "partial"



def test_coverage_rejects_sync_state_bound_to_another_canonical_match():
    states = [sync(i) for i in range(1, 7)]
    states[0] = sync(1)
    states[0].match_id = 999999
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=states,
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["overall_status"] == "failed"
    assert value["domains"][0]["status"] == "failed"


def test_coverage_without_canonical_fixture_crosswalk_never_claims_complete():
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=[sync(i) for i in range(1, 7)],
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["overall_status"] == "unknown"
    assert all(domain["status"] == "unknown" for domain in value["domains"])



def test_coverage_ignores_mutable_sync_state_updated_after_feature_cutoff():
    states = [sync(i) for i in range(1, 7)]
    states[0].updated_at = dt.datetime(2026, 12, 30, 11, tzinfo=dt.timezone.utc)
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=states,
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["overall_status"] == "unknown"
    assert value["domains"][0]["status"] == "unknown"


def test_coverage_requires_timestamped_success_for_complete_state():
    states = [sync(i) for i in range(1, 7)]
    states[0].last_success_at = None
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=states,
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["domains"][0]["status"] == "unknown"



def test_composed_evidence_keeps_identity_and_coverage_separate():
    home, away = teams()
    evidence = build_soccer_analysis_evidence(
        shadow(),
        match=match(),
        home_team=home,
        away_team=away,
        fixture_match_ids=[101],
        sync_states=[sync(i) for i in range(1, 7)],
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2,
        min_league_fixtures=2,
    )
    assert evidence["match"]["identity_status"] == "verified"
    assert evidence["coverage"]["overall_status"] == "complete"


def test_coverage_rejects_last_success_after_feature_cutoff():
    states = [sync(i) for i in range(1, 7)]
    states[0].last_success_at = dt.datetime(2026, 12, 30, 11, tzinfo=dt.timezone.utc)
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=states,
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["overall_status"] == "unknown"
    assert value["domains"][0]["status"] == "unknown"

def test_duplicate_sync_rows_fail_only_the_domains_referencing_that_fixture():
    states = [sync(i) for i in range(1, 7)]
    states.append(sync(1))
    value = build_soccer_coverage_evidence(
        shadow(), sync_states=states,
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert value["overall_status"] == "failed"
    assert value["domains"][0]["status"] == "failed"
    assert value["domains"][1]["status"] == "complete"
    assert value["domains"][2]["status"] == "complete"

    # A duplicate for a league-baseline fixture must fail that domain too,
    # without contaminating team-history domains that do not reference it.
    league_states = [sync(i) for i in range(1, 7)]
    league_states.append(sync(5))
    league_value = build_soccer_coverage_evidence(
        shadow(), sync_states=league_states,
        canonical_match_ids={i: i + 1000 for i in range(1, 7)},
        min_team_matches=2, min_league_fixtures=2,
    )
    assert league_value["overall_status"] == "failed"
    assert league_value["domains"][0]["status"] == "complete"
    assert league_value["domains"][1]["status"] == "complete"
    assert league_value["domains"][2]["status"] == "failed"
