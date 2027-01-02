from datetime import datetime, timedelta, timezone

import pytest

from app.engine.identity_claim_events import (
    IdentityClaimEvent,
    resolve_identity_claim_events,
)


START = datetime(2020, 1, 1, tzinfo=timezone.utc)
KNOWN = datetime(2027, 1, 1, tzinfo=timezone.utc)
IDENTITY_AT = datetime(2026, 12, 1, tzinfo=timezone.utc)


def event(event_id, *, status="verified", canonical_id=42, recorded_at=START,
          valid_from=START, valid_to=None, supersedes=None, provider="feed-a",
          external_id="game-1"):
    return IdentityClaimEvent(
        event_id=event_id, sport="NBA", entity_type="game", provider=provider,
        external_id=external_id, status=status, canonical_id=canonical_id,
        valid_from=valid_from, valid_to=valid_to, recorded_at=recorded_at,
        evidence_ref=f"evidence:{event_id}", source="manual-review",
        reviewer="reviewer-1", supersedes_event_id=supersedes,
    )


def resolve(rows, *, identity_valid_at=IDENTITY_AT, known_at=KNOWN, **key):
    args = {
        "sport": "NBA", "entity_type": "game", "provider": "feed-a",
        "external_id": "game-1", "identity_valid_at": identity_valid_at,
        "known_at": known_at,
    }
    args.update(key)
    return resolve_identity_claim_events(rows, **args)


def test_resolves_verified_claim_with_provenance():
    result = resolve([event("a")])
    assert result.status == "verified"
    assert result.canonical_id == 42
    assert result.event_id == "a"


def test_strict_known_at_excludes_event_recorded_at_cutoff():
    result = resolve([event("a", recorded_at=KNOWN)])
    assert result.status == "unresolved"


def test_later_supersession_hides_predecessor_without_deleting_history():
    correction = event("b", canonical_id=99, recorded_at=START + timedelta(days=2),
                      supersedes="a")
    rows = [event("a"), correction]
    assert resolve(rows).canonical_id == 99
    assert rows[0].canonical_id == 42


def test_revocation_supersedes_verified_claim():
    revoked = event("b", status="revoked", canonical_id=None,
                    recorded_at=START + timedelta(days=2), supersedes="a")
    result = resolve([event("a"), revoked])
    assert result.status == "revoked"
    assert result.canonical_id is None


def test_unresolved_successor_does_not_fall_back_to_old_verified_claim():
    unresolved = event("b", status="unresolved", canonical_id=None,
                       recorded_at=START + timedelta(days=2), supersedes="a")
    assert resolve([event("a"), unresolved]).status == "unresolved"


def test_two_independent_overlapping_verified_claims_are_conflict():
    result = resolve([event("a", canonical_id=42), event("b", canonical_id=99)])
    assert result.status == "conflict"
    assert result.candidate_ids == (42, 99)


def test_multiple_successors_from_one_event_are_conflict():
    rows = [
        event("a"),
        event("b", canonical_id=99, recorded_at=START + timedelta(days=1), supersedes="a"),
        event("c", canonical_id=100, recorded_at=START + timedelta(days=2), supersedes="a"),
    ]
    assert resolve(rows).status == "conflict"


def test_missing_supersession_parent_is_conflict():
    assert resolve([event("b", supersedes="missing")]).status == "conflict"


def test_supersession_requires_strictly_later_recorded_at():
    rows = [event("a"), event("b", recorded_at=START, supersedes="a")]
    assert resolve(rows).status == "conflict"


def test_valid_to_is_exclusive():
    row = event("a", valid_to=IDENTITY_AT)
    assert resolve([row]).status == "unresolved"


def test_events_are_provider_namespaced():
    rows = [event("a", provider="feed-b", canonical_id=88)]
    assert resolve(rows).status == "unresolved"


def test_non_verified_claim_cannot_carry_canonical_target():
    with pytest.raises(ValueError, match="non-verified"):
        resolve([event("a", status="conflict", canonical_id=42)])


def test_requires_timezone_aware_known_at():
    with pytest.raises(ValueError, match="timezone-aware"):
        resolve([event("a")], known_at=datetime(2027, 1, 1))


def test_one_shot_iterable_is_supported():
    result = resolve((row for row in [event("a")]))
    assert result.status == "verified"


def test_correction_is_not_visible_before_its_recorded_at_cutoff():
    correction = event("b", canonical_id=99, recorded_at=START + timedelta(days=2),
                       supersedes="a")
    result = resolve([event("a"), correction],
                     known_at=START + timedelta(days=1))
    assert result.status == "verified"
    assert result.canonical_id == 42


def test_independent_non_overlapping_validity_intervals_resolve_at_cutoff():
    old = event("a", canonical_id=42, valid_from=START,
                valid_to=IDENTITY_AT)
    new = event("b", canonical_id=99, valid_from=IDENTITY_AT)
    result = resolve([old, new], identity_valid_at=IDENTITY_AT)
    assert result.status == "verified"
    assert result.canonical_id == 99


def test_duplicate_event_ids_for_same_exact_key_fail_closed():
    rows = [event("same", canonical_id=42), event("same", canonical_id=99)]
    assert resolve(rows).status == "conflict"


def test_event_with_empty_optional_reviewer_is_rejected():
    row = IdentityClaimEvent(
        event_id="a", sport="NBA", entity_type="game", provider="feed-a",
        external_id="game-1", status="verified", canonical_id=42,
        valid_from=START, recorded_at=START, evidence_ref="evidence:a",
        source="manual-review", reviewer=" ",
    )
    with pytest.raises(ValueError, match="reviewer"):
        resolve([row])

def test_provider_game_key_does_not_alias_legacy_match_entity_type():
    result = resolve([event("a")], entity_type="match")
    assert result.status == "unresolved"

def test_event_rejects_legacy_match_entity_type():
    row = IdentityClaimEvent(
        event_id="a", sport="NBA", entity_type="match", provider="feed-a",
        external_id="game-1", status="verified", canonical_id=42,
        valid_from=START, recorded_at=START, evidence_ref="evidence:a",
        source="manual-review",
    )
    with pytest.raises(ValueError, match="entity_type"):
        resolve([row])



def test_future_supersession_preserves_predecessor_for_earlier_valid_time():
    future_start = IDENTITY_AT + timedelta(days=30)
    successor = event(
        "future-unresolved", status="unresolved", canonical_id=None,
        recorded_at=START + timedelta(days=10), valid_from=future_start,
        supersedes="a",
    )
    before = resolve(
        [event("a"), successor],
        identity_valid_at=IDENTITY_AT,
        known_at=KNOWN,
    )
    at_future_start = resolve(
        [event("a"), successor],
        identity_valid_at=future_start,
        known_at=KNOWN,
    )
    assert before.status == "verified"
    assert before.canonical_id == 42
    assert at_future_start.status == "unresolved"


def test_future_verified_correction_does_not_rewrite_earlier_identity():
    future_start = IDENTITY_AT + timedelta(days=30)
    successor = event(
        "future-correction", canonical_id=99,
        recorded_at=START + timedelta(days=10), valid_from=future_start,
        supersedes="a",
    )
    before = resolve(
        [event("a"), successor],
        identity_valid_at=IDENTITY_AT,
        known_at=KNOWN,
    )
    after = resolve(
        [event("a"), successor],
        identity_valid_at=future_start,
        known_at=KNOWN,
    )
    assert before.canonical_id == 42
    assert after.canonical_id == 99
