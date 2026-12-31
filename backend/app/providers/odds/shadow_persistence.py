"""Opt-in, isolated shadow persistence for bookmaker-level odds observations.

This adapter is intentionally not called by ProviderRegistry or any consumer.
The caller supplies an existing normalized response and an application-owned
SQLAlchemy Session. It never fetches data, commits, or changes legacy markets.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ...config import settings
from ..base import NormalizedMatch
from .observation_views import build_executable_markets
from .persistence import persist_executable_market

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OddsShadowPersistenceResult:
    enabled: bool
    observations_seen: int = 0
    markets_executable: int = 0
    snapshots_created: int = 0
    snapshots_idempotent: int = 0
    observations_unassigned: int = 0
    persistence_errors: int = 0


def persist_normalized_match_shadow(
    session: Session,
    normalized_match: NormalizedMatch,
    *,
    enabled: bool | None = None,
) -> OddsShadowPersistenceResult:
    """Persist complete executable markets without affecting the legacy DTO.

    A SAVEPOINT isolates each market. The caller owns the outer transaction and
    must decide when to commit/rollback. Errors are returned and logged; they
    never mutate normalized_match.markets or escape into the legacy path.
    """
    active = settings.odds_shadow_persistence_enabled if enabled is None else bool(enabled)
    if not active:
        return OddsShadowPersistenceResult(enabled=False)

    observations = normalized_match.observations
    if not isinstance(observations, list):
        logger.error("odds_shadow_invalid_observations", extra={"reason": "not_a_list"})
        return OddsShadowPersistenceResult(enabled=True, persistence_errors=1)

    markets = build_executable_markets(
        observations,
        home_name=normalized_match.home,
        away_name=normalized_match.away,
    )
    expected_outcomes = sum(len(market.outcomes) for market in markets)
    rejected = max(0, len(observations) - expected_outcomes)
    created = 0
    idempotent = 0
    errors = 0

    for market in markets:
        try:
            with session.begin_nested():
                _, was_created = persist_executable_market(session, market)
            if was_created:
                created += 1
            else:
                idempotent += 1
        except Exception as exc:  # shadow failures must not poison legacy processing
            errors += 1
            logger.exception(
                "odds_shadow_persistence_failed",
                extra={
                    "provider": market.provider,
                    "provider_event_id": market.provider_event_id,
                    "bookmaker_key": market.bookmaker_key,
                    "market_key": market.market_key,
                    "reason": type(exc).__name__,
                },
            )

    result = OddsShadowPersistenceResult(
        enabled=True,
        observations_seen=len(observations),
        markets_executable=len(markets),
        snapshots_created=created,
        snapshots_idempotent=idempotent,
        observations_unassigned=rejected,
        persistence_errors=errors,
    )
    logger.info(
        "odds_shadow_persistence_batch",
        extra={
            "observations_seen": result.observations_seen,
            "markets_executable": result.markets_executable,
            "snapshots_created": result.snapshots_created,
            "snapshots_idempotent": result.snapshots_idempotent,
            "observations_unassigned": result.observations_unassigned,
            "persistence_errors": result.persistence_errors,
        },
    )
    return result
