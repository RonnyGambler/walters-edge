"""Pure bookmaker/snapshot grouping for executable odds views.

Legacy NormalizedMatch.markets are consensus aggregates, never executable quotes.
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Optional

from ..base import OddsObservation


@dataclass(frozen=True)
class ExecutableMarket:
    provider: str
    provider_event_id: str
    bookmaker_key: str
    bookmaker_title: Optional[str]
    market_key: str
    period: str
    observed_at: dt.datetime
    received_at: dt.datetime
    raw_payload_hash: str
    normalizer_version: str
    outcomes: tuple[tuple[str, float, Optional[float]], ...]

    @property
    def line(self) -> Optional[float]:
        """Common line for totals; spread lines remain outcome-specific."""
        if self.market_key == "totals" and self.outcomes:
            return self.outcomes[0][2]
        return None


@dataclass(frozen=True)
class ConsensusMarketView:
    """Non-executable summary copied from the legacy aggregated market."""
    market_key: str
    values: tuple[tuple[str, object], ...]
    source_kind: str = "legacy_consensus"
    executable: bool = False


def _canonical_market(value: str) -> Optional[str]:
    key = value.strip().lower()
    if key in {"h2h", "moneyline", "1x2"}:
        return "h2h"
    if key in {"spread", "spreads", "handicap"}:
        return "spread"
    if key in {"total", "totals"}:
        return "totals"
    return None


def _canonical_outcome(
    value: str, *, home_name: Optional[str] = None, away_name: Optional[str] = None,
) -> Optional[str]:
    key = " ".join(value.strip().lower().replace("_", " ").split())
    aliases = {
        "home": "home", "home team": "home",
        "away": "away", "away team": "away",
        "draw": "draw", "tie": "draw",
        "over": "over", "under": "under",
    }
    if key in aliases:
        return aliases[key]
    if home_name and key == " ".join(home_name.strip().lower().replace("_", " ").split()):
        return "home"
    if away_name and key == " ".join(away_name.strip().lower().replace("_", " ").split()):
        return "away"
    return None


def build_executable_markets(
    observations: list[OddsObservation] | tuple[OddsObservation, ...],
    *,
    home_name: Optional[str] = None,
    away_name: Optional[str] = None,
) -> list[ExecutableMarket]:
    """Build only complete same-book, same-market, same-period, same-snapshot markets.

    Rows with unknown bookmaker identity, unsupported markets/outcomes, duplicate
    outcomes, or incompatible lines are excluded. No cross-book completion occurs.
    """
    groups: dict[tuple, list[OddsObservation]] = {}
    for row in observations:
        market = _canonical_market(row.market_key)
        outcome = (
            _canonical_outcome(row.outcome_key, home_name=home_name, away_name=away_name)
            or _canonical_outcome(row.outcome_name, home_name=home_name, away_name=away_name)
        )
        valid_time = all(
            isinstance(value, dt.datetime) and value.tzinfo is not None and value.utcoffset() is not None
            for value in (row.observed_at, row.received_at)
        )
        valid_price = (
            isinstance(row.odds_decimal, (int, float))
            and not isinstance(row.odds_decimal, bool)
            and math.isfinite(float(row.odds_decimal))
            and float(row.odds_decimal) > 1.0
        )
        valid_line = row.line is None or (
            isinstance(row.line, (int, float))
            and not isinstance(row.line, bool)
            and math.isfinite(float(row.line))
        )
        if market is None or outcome is None or not row.bookmaker_key or not valid_time or not valid_price or not valid_line:
            continue
        key = (
            row.provider, row.provider_event_id, row.bookmaker_key, market,
            row.period, row.raw_payload_hash, row.observed_at, row.received_at,
            row.normalizer_version,
        )
        groups.setdefault(key, []).append(row)

    required = {"h2h": {"home", "draw", "away"},
                "spread": {"home", "away"},
                "totals": {"over", "under"}}
    result: list[ExecutableMarket] = []
    for key, rows in groups.items():
        provider, event_id, book_key, market, period, payload_hash, observed, received, version = key
        by_outcome: dict[str, OddsObservation] = {}
        duplicate = False
        for row in rows:
            outcome = (
                _canonical_outcome(row.outcome_key, home_name=home_name, away_name=away_name)
                or _canonical_outcome(row.outcome_name, home_name=home_name, away_name=away_name)
            )
            if outcome in by_outcome:
                duplicate = True
                break
            by_outcome[outcome] = row
        if duplicate or set(by_outcome) != required[market]:
            continue
        ordered = sorted(by_outcome)
        if market == "h2h" and any(by_outcome[k].line is not None for k in ordered):
            continue
        if market == "spread":
            home_line, away_line = by_outcome["home"].line, by_outcome["away"].line
            if home_line is None or away_line is None or abs(float(home_line) + float(away_line)) > 1e-6:
                continue
        if market == "totals":
            over_line, under_line = by_outcome["over"].line, by_outcome["under"].line
            if over_line is None or under_line is None or abs(float(over_line) - float(under_line)) > 1e-6:
                continue
        outcomes = tuple(
            (name, float(by_outcome[name].odds_decimal), by_outcome[name].line)
            for name in ordered
        )
        title = next((r.bookmaker_title for r in rows if r.bookmaker_title), None)
        result.append(ExecutableMarket(
            provider=provider, provider_event_id=event_id, bookmaker_key=book_key,
            bookmaker_title=title, market_key=market, period=period,
            observed_at=observed, received_at=received, raw_payload_hash=payload_hash,
            normalizer_version=version, outcomes=outcomes,
        ))
    return sorted(result, key=lambda m: (m.market_key, m.bookmaker_key, m.raw_payload_hash))


def legacy_consensus_view(market_key: str, market_values: dict) -> ConsensusMarketView:
    """Label an existing aggregate as consensus-only; never as a bookmaker quote."""
    return ConsensusMarketView(
        market_key=market_key,
        values=tuple(sorted(market_values.items(), key=lambda item: item[0])),
    )
