from datetime import datetime, timezone

import pytest

from app.engine.identity_crosswalk import IdentityRecord
from app.engine.nba_game_identity import resolve_nba_game_identity


AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)
START = datetime(2020, 1, 1, tzinfo=timezone.utc)


def record(entity_type, external_id, internal_id, *, sport="NBA", status="verified"):
    return IdentityRecord(
        sport=sport, entity_type=entity_type, provider="feed-a",
        external_id=external_id, internal_id=internal_id, status=status,
        valid_from=START,
    )


def records():
    return [
        record("game", "game-1", 90),
        record("team", "home-x", 10),
        record("team", "away-y", 20),
    ]


def canonical_match(**overrides):
    value = {"id": 90, "sport": "NBA", "home_team_id": 10, "away_team_id": 20}
    value.update(overrides)
    return value


def resolve(rows=None, match=None, **overrides):
    args = {
        "provider": "feed-a", "provider_game_id": "game-1",
        "provider_home_team_id": "home-x", "provider_away_team_id": "away-y",
        "as_of": AS_OF, "canonical_match": canonical_match() if match is None else match,
    }
    args.update(overrides)
    return resolve_nba_game_identity(records() if rows is None else rows, **args)


def test_resolves_exact_game_and_both_canonical_teams():
    result = resolve()
    assert result.status == "verified"
    assert result.canonical_match_id == 90
    assert result.canonical_team_ids == (10, 20)


def test_accepts_reversed_provider_team_orientation_for_same_pair():
    result = resolve(
        provider_home_team_id="away-y", provider_away_team_id="home-x",
        match=canonical_match(home_team_id=20, away_team_id=10),
    )
    assert result.status == "verified"
    assert result.canonical_team_ids == (20, 10)


def test_rejects_wrong_participants():
    result = resolve(match=canonical_match(away_team_id=30))
    assert result.status == "conflict"
    assert result.reason == "canonical_participants_mismatch"


def test_rejects_game_mapping_to_another_match():
    rows = [record("game", "game-1", 91), *records()[1:]]
    assert resolve(rows=rows).reason == "game_mapping_target_mismatch"


def test_unresolved_game_identity_fails_closed():
    rows = [record("team", "home-x", 10), record("team", "away-y", 20)]
    assert resolve(rows=rows).status == "unresolved"


def test_conflicting_game_identity_fails_closed():
    rows = records() + [record("game", "game-1", None, status="conflict")]
    assert resolve(rows=rows).status == "conflict"


def test_rejects_wrong_sport_canonical_match():
    result = resolve(match=canonical_match(sport="NFL"))
    assert result.status == "conflict"


def test_unresolved_team_identity_fails_closed():
    rows = [records()[0], records()[2]]
    assert resolve(rows=rows).status == "unresolved"


def test_rejects_duplicate_provider_participant_ids():
    with pytest.raises(ValueError, match="participants must differ"):
        resolve(provider_away_team_id="home-x")


def test_requires_timezone_aware_as_of():
    with pytest.raises(ValueError, match="timezone-aware"):
        resolve(as_of=datetime(2026, 12, 1))


def test_resolves_all_identities_from_one_shot_record_iterable():
    result = resolve((row for row in records()))
    assert result.status == "verified"
    assert result.canonical_match_id == 90
    assert result.canonical_team_ids == (10, 20)

def test_does_not_alias_provider_match_entity_type_to_game():
    rows = [
        record("match", "game-1", 90),
        record("team", "home-x", 10),
        record("team", "away-y", 20),
    ]
    result = resolve(rows=rows)
    assert result.status == "unresolved"
    assert result.reason == "game_identity_not_verified"
