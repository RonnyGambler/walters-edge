"""Pure, fail-closed resolution contract for namespaced provider identities.

This module deliberately does not persist mappings or infer identity from labels,
dates, venues, or numeric-ID coincidence. A database adapter can supply records
once the persistence and review policy has been approved.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional


STATUSES = frozenset({"verified", "unresolved", "conflict", "revoked"})


@dataclass(frozen=True)
class IdentityRecord:
    sport: str
    entity_type: str
    provider: str
    external_id: str
    internal_id: Optional[int]
    status: str
    valid_from: datetime
    valid_to: Optional[datetime] = None


@dataclass(frozen=True)
class IdentityResolution:
    status: str
    internal_id: Optional[int] = None
    candidate_ids: tuple[int, ...] = ()


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")


def _validate_record(record: IdentityRecord) -> None:
    if not isinstance(record, IdentityRecord):
        raise TypeError("records must contain IdentityRecord values")
    for field in ("sport", "entity_type", "provider", "external_id"):
        value = getattr(record, field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
    if record.status not in STATUSES:
        raise ValueError("unsupported identity status")
    if record.status == "verified" and (
        isinstance(record.internal_id, bool) or not isinstance(record.internal_id, int)
        or record.internal_id <= 0
    ):
        raise ValueError("verified identity requires a positive internal_id")
    if record.status != "verified" and record.internal_id is not None:
        raise ValueError("non-verified identity cannot expose an internal_id")
    _aware(record.valid_from, "valid_from")
    if record.valid_to is not None:
        _aware(record.valid_to, "valid_to")
        if record.valid_to <= record.valid_from:
            raise ValueError("valid_to must be later than valid_from")


def resolve_identity(
    records: Iterable[IdentityRecord],
    *,
    sport: str,
    entity_type: str,
    provider: str,
    external_id: str,
    as_of: datetime,
) -> IdentityResolution:
    """Resolve one exact provider-scoped ID at an explicit point in time.

    Expired and not-yet-valid rows are ignored. An active revocation is a
    tombstone for this exact provider key and suppresses older active mappings.
    Multiple active rows, an explicit conflict, or any competing unresolved
    row fail closed. No fuzzy or cross-provider matching is performed.
    """
    for field, value in (
        ("sport", sport), ("entity_type", entity_type),
        ("provider", provider), ("external_id", external_id),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a non-empty string")
    _aware(as_of, "as_of")

    matching = []
    for record in records:
        _validate_record(record)
        if (
            record.sport == sport
            and record.entity_type == entity_type
            and record.provider == provider
            and record.external_id == external_id
            and record.valid_from <= as_of
            and (record.valid_to is None or as_of < record.valid_to)
        ):
            matching.append(record)

    # Revocation must suppress any overlapping older verified row; otherwise a
    # stale mapping could remain resolvable after its explicit revocation.
    if any(record.status == "revoked" for record in matching):
        return IdentityResolution("unknown")
    if not matching:
        return IdentityResolution("unknown")
    if any(record.status == "conflict" for record in matching):
        return IdentityResolution("conflict")
    verified = {record.internal_id for record in matching if record.status == "verified"}
    unresolved = any(record.status == "unresolved" for record in matching)
    if unresolved or len(verified) > 1:
        return IdentityResolution("conflict" if verified else "unresolved",
                                  candidate_ids=tuple(sorted(verified)))
    if len(verified) == 1:
        internal_id = next(iter(verified))
        return IdentityResolution("verified", internal_id, (internal_id,))
    return IdentityResolution("unresolved")
