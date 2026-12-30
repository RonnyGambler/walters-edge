"""Offline tests for strict bitemporal player identity resolution."""
import datetime as dt

import pytest

from app.engine.player_identity import resolve_player_identity

UTC = dt.timezone.utc
VALID_AT = dt.datetime(2026, 12, 30, 12, tzinfo=UTC)
KNOWN_AT = dt.datetime(2026, 12, 30, 13, tzinfo=UTC)


def row(**overrides):
    value = {
        "provider": "api_football",
        "sport": "SOC",
        "provider_player_id": "501",
        "canonical_player_id": 9001,
        "valid_from": dt.datetime(2020, 1, 1, tzinfo=UTC),
        "valid_to": None,
        "recorded_at": dt.datetime(2026, 1, 1, tzinfo=UTC),
    }
    value.update(overrides)
    return value


def resolve(rows):
    return resolve_player_identity(
        rows,
        provider="api_football",
        sport="soc",
        provider_player_id=501,
        identity_valid_at=VALID_AT,
        known_at=KNOWN_AT,
    )


def test_exact_single_bitemporal_mapping_is_verified():
    result = resolve([row()])
    assert result["status"] == "verified"
    assert result["canonical_player_id"] == 9001
    assert result["candidate_count"] == 1


def test_missing_mapping_is_unresolved_not_name_matched():
    result = resolve([])
    assert result["status"] == "unresolved"
    assert result["canonical_player_id"] is None


def test_mapping_recorded_at_or_after_cutoff_is_not_used():
    result = resolve([row(recorded_at=KNOWN_AT)])
    assert result["status"] == "unresolved"


def test_mapping_for_another_provider_or_sport_is_not_used():
    result = resolve([row(provider="other"), row(sport="NBA")])
    assert result["status"] == "unresolved"


def test_mapping_must_be_valid_at_the_observation_time():
    result = resolve([row(
        valid_from=dt.datetime(2027, 1, 1, tzinfo=UTC),
        valid_to=dt.datetime(2027, 2, 1, tzinfo=UTC),
    )])
    assert result["status"] == "unresolved"


def test_overlapping_mappings_are_conflicts_even_if_same_canonical_id():
    result = resolve([row(), row(recorded_at=dt.datetime(2026, 2, 1, tzinfo=UTC))])
    assert result["status"] == "conflict"
    assert result["candidate_count"] == 2


def test_overlapping_mappings_to_different_players_are_conflicts():
    result = resolve([row(), row(canonical_player_id=9002)])
    assert result["status"] == "conflict"
    assert result["canonical_player_id"] is None


def test_non_overlapping_historical_mapping_selects_only_active_row():
    result = resolve([
        row(
            canonical_player_id=9000,
            valid_from=dt.datetime(2020, 1, 1, tzinfo=UTC),
            valid_to=dt.datetime(2025, 1, 1, tzinfo=UTC),
        ),
        row(
            canonical_player_id=9001,
            valid_from=dt.datetime(2025, 1, 1, tzinfo=UTC),
        ),
    ])
    assert result["status"] == "verified"
    assert result["canonical_player_id"] == 9001


def test_invalid_interval_and_naive_timestamps_fail_closed():
    with pytest.raises(ValueError, match="later than"):
        resolve([row(valid_to=dt.datetime(2020, 1, 1, tzinfo=UTC))])
    with pytest.raises(ValueError, match="timezone-aware"):
        resolve_player_identity(
            [row()],
            provider="api_football",
            sport="SOC",
            provider_player_id="501",
            identity_valid_at=dt.datetime(2026, 12, 30, 12),
            known_at=KNOWN_AT,
        )



def test_append_only_correction_supersedes_old_mapping_only_after_known_at():
    old = row(event_id="player-map-v1")
    correction = row(
        event_id="player-map-v2",
        supersedes_event_id="player-map-v1",
        canonical_player_id=9002,
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    before = resolve_player_identity(
        [old, correction],
        provider="api_football",
        sport="SOC",
        provider_player_id=501,
        identity_valid_at=VALID_AT,
        known_at=dt.datetime(2026, 12, 30, 12, 15, tzinfo=UTC),
    )
    after = resolve([old, correction])
    assert before["status"] == "verified"
    assert before["canonical_player_id"] == 9001
    assert after["status"] == "verified"
    assert after["canonical_player_id"] == 9002


def test_append_only_revoke_removes_mapping_without_rewriting_history():
    revoke = {
        "provider": "api_football",
        "sport": "SOC",
        "provider_player_id": "501",
        "event_type": "revoke",
        "event_id": "player-revoke-v1",
        "supersedes_event_id": "player-map-v1",
        "recorded_at": dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    }
    result = resolve([row(event_id="player-map-v1"), revoke])
    assert result["status"] == "unresolved"


def test_future_revoke_does_not_change_earlier_knowledge_cutoff():
    revoke = {
        "provider": "api_football",
        "sport": "SOC",
        "provider_player_id": "501",
        "event_type": "revoke",
        "event_id": "player-revoke-v1",
        "supersedes_event_id": "player-map-v1",
        "recorded_at": dt.datetime(2026, 12, 30, 14, 0, tzinfo=UTC),
    }
    result = resolve([row(event_id="player-map-v1"), revoke])
    assert result["status"] == "verified"
    assert result["canonical_player_id"] == 9001


def test_invalid_or_duplicate_crosswalk_event_ids_fail_closed():
    with pytest.raises(ValueError, match="requires event_id"):
        resolve([row(supersedes_event_id="old")])
    with pytest.raises(ValueError, match="must be unique"):
        resolve([row(event_id="same"), row(event_id="same")])



def test_revoke_event_requires_explicit_mapping_event_target():
    with pytest.raises(ValueError, match="requires supersedes_event_id"):
        resolve([{
            "provider": "api_football",
            "sport": "SOC",
            "provider_player_id": "501",
            "event_type": "revoke",
            "event_id": "revoke-without-target",
            "recorded_at": dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
        }])


def test_correction_requires_existing_earlier_target_in_same_scope():
    correction = row(
        event_id="player-map-v2",
        supersedes_event_id="missing-event",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="earlier event in the same crosswalk scope"):
        resolve([row(event_id="player-map-v1"), correction])

    future_target = row(
        event_id="player-map-v3",
        recorded_at=dt.datetime(2026, 12, 30, 12, 45, tzinfo=UTC),
    )
    correction_before_target = row(
        event_id="player-map-v4",
        supersedes_event_id="player-map-v3",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="recorded after its target"):
        resolve([future_target, correction_before_target])


def test_correction_cannot_supersede_event_from_another_provider_scope():
    other_scope = row(provider="other", event_id="foreign-player-event")
    correction = row(
        event_id="local-correction",
        supersedes_event_id="foreign-player-event",
        recorded_at=dt.datetime(2026, 12, 30, 12, 30, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="same crosswalk scope"):
        resolve([other_scope, row(event_id="local-player-event"), correction])
