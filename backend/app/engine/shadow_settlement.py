"""Settlement of offline SOC 1X2 shadow predictions; never touches live bets."""
from __future__ import annotations

import datetime as dt

from sqlalchemy import String, cast, or_, select

from ..models import Match, ShadowPrediction


UTC = dt.timezone.utc


def _outcome(home_score: int, away_score: int) -> str:
    if home_score > away_score:
        return "home_win"
    if home_score < away_score:
        return "away_win"
    return "draw"


def settle_soccer_shadow_predictions(
    db, *, limit: int = 500, now: dt.datetime | None = None
) -> int:
    """Settle eligible final SOC 1X2 rows only after kickoff; caller owns transaction."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5000:
        raise ValueError("limit must be an integer between 1 and 5000")

    cutoff = now or dt.datetime.now(UTC)
    if not isinstance(cutoff, dt.datetime) or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    cutoff = cutoff.astimezone(UTC)

    rows = db.execute(
        select(ShadowPrediction, Match)
        .join(Match, Match.id == ShadowPrediction.match_id)
        .where(
            ShadowPrediction.sport == "SOC",
            ShadowPrediction.market == "1x2",
            or_(
                ShadowPrediction.result.is_(None),
                cast(ShadowPrediction.result, String) == "null",
            ),
            Match.sport == "SOC",
            Match.status == "final",
            Match.kickoff <= cutoff,
            Match.home_score.is_not(None),
            Match.away_score.is_not(None),
        )
        .order_by(Match.kickoff.asc(), ShadowPrediction.id.asc())
        .limit(limit)
        .with_for_update(of=ShadowPrediction, skip_locked=True)
    ).all()

    settled = 0
    for prediction, match in rows:
        home_score, away_score = match.home_score, match.away_score
        if (
            isinstance(home_score, bool) or not isinstance(home_score, int) or home_score < 0
            or isinstance(away_score, bool) or not isinstance(away_score, int) or away_score < 0
        ):
            continue
        # Recheck before mutation; this also protects callers that reuse a session.
        if prediction.result is not None:
            continue
        prediction.result = {
            "outcome": _outcome(home_score, away_score),
            "home_score": home_score,
            "away_score": away_score,
            "settlement_method": "final_match_score",
        }
        prediction.settled_at = cutoff
        settled += 1
    return settled
