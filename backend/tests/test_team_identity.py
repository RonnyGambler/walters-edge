"""Offline tests for bitemporal team and player-team identity resolution."""
import datetime as dt

import pytest

from app.engine.team_identity import resolve_player_team_affiliation, resolve_team_identity

UTC = dt.timezone.utc
VALID_AT = dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
KNOWN_AT = dt.datetime(2026, 12, 30, 13, tzinfo=UTC)


def team_row(**overrides):
    value = {
        "provider": "api_football",
        "sport": "SOC",
        "provider_team_id": "101",
        "canonical_team_id": 7001,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }
    value.update(overrides)
    return value


def resolve_team(rows):
    return resolve_team_identity(
        rows,
        provider="api_football",
        sport="soc",
        provider_team_id=101,
        identity_valid_at=VALID_AT,
        known_at=KNOWN_AT,
    )


def affiliation_row(**overrides):
    value = {
        "canonical_player_id": 9001,
        "sport": "SOC",
        "canonical_team_id": 7001,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }
    value.update(overrides)
    return value


def resolve_affiliation(rows):
    return resolve_player_team_affiliation(
        rows,
        canonical_player_id=9001,
        sport="soc",
        identity_valid_at=VALID_AT,
        known_at=KNOWN_AT,
    )


def test_exact_team_crosswalk_is_verified():
    result = resolve_team([team_row()])
    assert result["status"] == "verified"
    assert result["canonical_team_id"] == 7001
    assert result["candidate_count"] == 1


def test_missing_team_crosswalk_is_unresolved():
    result = resolve_team([])
    assert result["status"] == "unresolved"
    assert result["canonical_team_id"] is None


def test_team_mapping_recorded_at_cutoff_is_not_visible():
    assert resolve_team([team_row(recorded_at=KNOWN_AT)])["status"] == "unresolved"


def test_team_crosswalk_is_namespaced_by_provider_and_sport():
    result = resolve_team([team_row(provider="other"), team_row(sport="NBA")])
    assert result["status"] == "unresolved"


def test_team_crosswalk_requires_valid_time_interval():
    result = resolve_team([team_row(
        valid_from=dt.datetime(2027, 1, 1, tzinfo=UTC),
        valid_to=dt.datetime(2027, 2, 1, tzinfo=UTC),
    )])
    assert result["status"] == "unresolved"


def test_overlapping_team_crosswalks_conflict_even_for_same_team():
    result = resolve_team([team_row(), team_row(recorded_at=dt.datetime(2026, 2, 1, tzinfo=UTC))])
    assert result["status"] == "conflict"
    assert result["canonical_team_id"] is None


def test_non_overlapping_team_history_selects_active_mapping():
    result = resolve_team([
        team_row(canonical_team_id=7000, valid_to=dt.datetime(2025, 1, 1, tzinfo=UTC)),
        team_row(canonical_team_id=7001, valid_from=dt.datetime(2025, 1, 1, tzinfo=UTC)),
    ])
    assert result["status"] == "verified"
    assert result["canonical_team_id"] == 7001


def test_team_resolver_rejects_naive_cutoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        resolve_team_identity(
            [team_row()], provider="api_football", sport="SOC",
            provider_team_id=101,
            identity_valid_at=dt.datetime(2026, 12, 30, 12),
            known_at=KNOWN_AT,
        )


def test_exact_player_team_affiliation_is_verified():
    result = resolve_affiliation([affiliation_row()])
    assert result["status"] == "verified"
    assert result["canonical_team_id"] == 7001


def test_missing_player_team_affiliation_is_unresolved():
    result = resolve_affiliation([])
    assert result["status"] == "unresolved"
    assert result["canonical_team_id"] is None


def test_player_team_affiliation_recorded_at_cutoff_is_not_visible():
    result = resolve_affiliation([affiliation_row(recorded_at=KNOWN_AT)])
    assert result["status"] == "unresolved"


def test_player_team_affiliation_ignores_other_players_and_sports():
    result = resolve_affiliation([
        affiliation_row(canonical_player_id=9002),
        affiliation_row(sport="NBA"),
    ])
    assert result["status"] == "unresolved"


def test_player_transfer_is_resolved_by_non_overlapping_intervals():
    result = resolve_affiliation([
        affiliation_row(
            canonical_team_id=7000,
            valid_from=dt.datetime(2020, 1, 1, tzinfo=UTC),
            valid_to=dt.datetime(2025, 7, 1, tzinfo=UTC),
        ),
        affiliation_row(
            canonical_team_id=7001,
            valid_from=dt.datetime(2025, 7, 1, tzinfo=UTC),
        ),
    ])
    assert result["status"] == "verified"
    assert result["canonical_team_id"] == 7001


def test_overlapping_affiliations_conflict_instead_of_picking_a_team():
    result = resolve_affiliation([
        affiliation_row(canonical_team_id=7000),
        affiliation_row(canonical_team_id=7001, recorded_at=dt.datetime(2026, 2, 1, tzinfo=UTC)),
    ])
    assert result["status"] == "conflict"
    assert result["canonical_team_id"] is None
    assert result["candidate_count"] == 2


def test_affiliation_with_invalid_interval_fails_closed():
    with pytest.raises(ValueError, match="later than"):
        resolve_affiliation([affiliation_row(
            valid_from=dt.datetime(2020, 1, 1, tzinfo=UTC),
            valid_to=dt.datetime(2020, 1, 1, tzinfo=UTC),
        )])


def test_affiliation_rejects_invalid_canonical_ids_and_naive_timestamps():
    with pytest.raises(ValueError, match="positive integer"):
        resolve_affiliation([affiliation_row(canonical_team_id=True)])
    with pytest.raises(ValueError, match="timezone-aware"):
        resolve_player_team_affiliation(
            [affiliation_row()], canonical_player_id=9001, sport="SOC",
            identity_valid_at=dt.datetime(2026, 12, 30, 12), known_at=KNOWN_AT,
        )



def test_team_mapping_correction_supersedes_old_event_as_of_known_at():
    old = team_row(event_id="team-map-v1")
    correction = team_row(
        event_id="team-map-v2",
        supersedes_event_id="team-map-v1",
        canonical_team_id=7002,
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    before = resolve_team_identity(
        [old, correction],
        provider="api_football",
        sport="SOC",
        provider_team_id=101,
        identity_valid_at=VALID_AT,
        known_at=dt.datetime(2026, 12, 30, 12, 15, tzinfo=UTC),
    )
    after = resolve_team([old, correction])
    assert before["canonical_team_id"] == 7001
    assert after["canonical_team_id"] == 7002


def test_team_revoke_event_removes_mapping_without_mutating_old_row():
    revoke = {
        "provider": "api_football",
        "sport": "SOC",
        "provider_team_id": "101",
        "event_type": "revoke",
        "event_id": "team-revoke-v1",
        "supersedes_event_id": "team-map-v1",
        "recorded_at": dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    }
    result = resolve_team([team_row(event_id="team-map-v1"), revoke])
    assert result["status"] == "unresolved"


def test_player_affiliation_correction_and_revoke_are_bitemporal():
    old = affiliation_row(event_id="affiliation-v1")
    correction = affiliation_row(
        event_id="affiliation-v2",
        supersedes_event_id="affiliation-v1",
        canonical_team_id=7002,
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    result = resolve_affiliation([old, correction])
    assert result["status"] == "verified"
    assert result["canonical_team_id"] == 7002
    revoke = {
        "canonical_player_id": 9001,
        "sport": "SOC",
        "event_type": "revoke",
        "event_id": "affiliation-revoke-v1",
        "supersedes_event_id": "affiliation-v2",
        "recorded_at": dt.datetime(2026, 12, 30, 12, 45, tzinfo=UTC),
    }
    assert resolve_affiliation([old, correction, revoke])["status"] == "unresolved"


def test_team_and_affiliation_event_ids_must_be_unique_and_superseding_rows_named():
    with pytest.raises(ValueError, match="requires event_id"):
        resolve_team([team_row(supersedes_event_id="old")])
    with pytest.raises(ValueError, match="must be unique"):
        resolve_team([team_row(event_id="same"), team_row(event_id="same")])
    with pytest.raises(ValueError, match="requires event_id"):
        resolve_affiliation([affiliation_row(supersedes_event_id="old")])



def test_team_revoke_event_requires_explicit_mapping_event_target():
    with pytest.raises(ValueError, match="requires supersedes_event_id"):
        resolve_team([{
            "provider": "api_football",
            "sport": "SOC",
            "provider_team_id": "101",
            "event_type": "revoke",
            "event_id": "team-revoke-without-target",
            "recorded_at": dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
        }])


def test_team_correction_requires_existing_earlier_target():
    correction = team_row(
        event_id="team-map-v2",
        supersedes_event_id="missing-event",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="earlier event in the same crosswalk scope"):
        resolve_team([team_row(event_id="team-map-v1"), correction])


def test_affiliation_revoke_requires_explicit_target():
    with pytest.raises(ValueError, match="requires supersedes_event_id"):
        resolve_affiliation([{
            "canonical_player_id": 9001,
            "sport": "SOC",
            "event_type": "revoke",
            "event_id": "affiliation-revoke-without-target",
            "recorded_at": dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
        }])


def test_affiliation_correction_requires_existing_earlier_target():
    correction = affiliation_row(
        event_id="affiliation-v2",
        supersedes_event_id="missing-event",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="earlier event in the same crosswalk scope"):
        resolve_affiliation([affiliation_row(event_id="affiliation-v1"), correction])


def test_team_correction_cannot_supersede_event_from_another_provider_scope():
    foreign = team_row(provider="other", event_id="foreign-team-event")
    correction = team_row(
        event_id="local-team-correction",
        supersedes_event_id="foreign-team-event",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="same crosswalk scope"):
        resolve_team([foreign, team_row(event_id="local-team-event"), correction])


def test_affiliation_correction_cannot_supersede_another_player_event():
    foreign = affiliation_row(canonical_player_id=9002, event_id="foreign-affiliation")
    correction = affiliation_row(
        event_id="local-affiliation-correction",
        supersedes_event_id="foreign-affiliation",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="same crosswalk scope"):
        resolve_affiliation([foreign, affiliation_row(event_id="local-affiliation"), correction])


def test_affiliation_rejects_boolean_or_non_integer_player_identity_rows():
    for malformed_id in (True, 9001.0, "9001", 0, -1):
        with pytest.raises(ValueError, match="canonical_player_id must be a positive integer"):
            resolve_player_team_affiliation(
                [affiliation_row(canonical_player_id=malformed_id)],
                canonical_player_id=1 if malformed_id is True else 9001,
                sport="SOC",
                identity_valid_at=VALID_AT,
                known_at=KNOWN_AT,
            )
