import datetime as dt

import pytest

from .nba_walkforward import NBAWalkForwardReport
from .soccer_walkforward import SoccerWalkForwardReport
from .walkforward_summary import summarize_nba_report, summarize_soccer_report


UTC = dt.timezone.utc
START = dt.datetime(2026, 1, 1, tzinfo=UTC)
END = dt.datetime(2026, 2, 1, tzinfo=UTC)


def test_soccer_summary_preserves_soccer_only_metrics_and_metadata():
    report = SoccerWalkForwardReport(
        league="Premier League",
        start=START,
        end=END,
        evaluated=42,
        skipped=8,
        mean_brier=0.57,
        mean_log_loss=1.04,
        fixtures=(),
        engine_version="soc-xg-test-v1",
    )

    summary = summarize_soccer_report(report)

    assert summary.sport == "SOC"
    assert summary.scope == "Premier League"
    assert summary.engine_version == "soc-xg-test-v1"
    assert summary.data_sources == ("api_football",)
    assert summary.availability_policy == "final_match_and_both_team_stats_date_and_updated_at_before_target_kickoff"
    assert summary.invalid_targets == 0
    assert (summary.start, summary.end) == (START, END)
    assert (summary.evaluated, summary.skipped, summary.total_candidates) == (42, 8, 50)
    assert [(m.name, m.value, m.unit) for m in summary.metrics] == [
        ("brier_score", 0.57, "multiclass_probability_score"),
        ("log_loss", 1.04, "nats_per_fixture"),
    ]


def test_nba_summary_preserves_point_error_metrics_only():
    report = NBAWalkForwardReport(
        provider="verified-provider",
        start=START,
        end=END,
        evaluated=30,
        skipped=5,
        mean_absolute_error=11.2,
        root_mean_squared_error=14.6,
        games=(),
        engine_version="nba-efficiency-test-v1",
        invalid_targets=2,
        normalizer_versions=("normalizer-v1", "normalizer-v2"),
    )

    summary = summarize_nba_report(report)

    assert summary.sport == "NBA"
    assert summary.scope == "verified-provider"
    assert summary.engine_version == "nba-efficiency-test-v1"
    assert (summary.start, summary.end) == (START, END)
    assert (summary.evaluated, summary.skipped, summary.total_candidates) == (30, 5, 35)
    assert summary.invalid_targets == 2
    assert summary.normalizer_versions == ("normalizer-v1", "normalizer-v2")
    assert [(m.name, m.value, m.unit) for m in summary.metrics] == [
        ("mean_absolute_error", 11.2, "points"),
        ("root_mean_squared_error", 14.6, "points"),
    ]


@pytest.mark.parametrize("value", [True, -0.1, 2.01, float("nan"), float("inf")])
def test_soccer_summary_rejects_invalid_metric_values(value):
    report = SoccerWalkForwardReport(
        league="Premier League", start=START, end=END,
        evaluated=1, skipped=0, mean_brier=value, mean_log_loss=1.0,
        fixtures=(),
    )
    with pytest.raises(ValueError):
        summarize_soccer_report(report)


@pytest.mark.parametrize("counts", [(True, 0), (-1, 0), (1, False), (0, -1)])
def test_summary_rejects_invalid_counts(counts):
    report = NBAWalkForwardReport(
        provider="provider", start=START, end=END,
        evaluated=counts[0], skipped=counts[1],
        mean_absolute_error=1.0, root_mean_squared_error=1.0, games=(),
    )
    with pytest.raises(ValueError):
        summarize_nba_report(report)


def test_summary_rejects_wrong_sport_report_type():
    report = NBAWalkForwardReport(
        provider="provider", start=START, end=END,
        evaluated=0, skipped=0, mean_absolute_error=None,
        root_mean_squared_error=None, games=(),
    )
    with pytest.raises(TypeError):
        summarize_soccer_report(report)



@pytest.mark.parametrize(
    "overrides",
    [
        {"start": dt.datetime(2026, 1, 1)},
        {"start": END, "end": START},
        {"engine_version": "   "},
        {"league": "   "},
    ],
)
def test_soccer_summary_rejects_invalid_report_metadata(overrides):
    values = dict(
        league="Premier League", start=START, end=END,
        evaluated=0, skipped=0, mean_brier=None, mean_log_loss=None,
        fixtures=(), engine_version="soc-xg-v1",
    )
    values.update(overrides)
    report = SoccerWalkForwardReport(**values)
    with pytest.raises(ValueError):
        summarize_soccer_report(report)


def test_nba_summary_rejects_empty_provider_scope():
    report = NBAWalkForwardReport(
        provider=" ", start=START, end=END,
        evaluated=0, skipped=0, mean_absolute_error=None,
        root_mean_squared_error=None, games=(),
    )
    with pytest.raises(ValueError):
        summarize_nba_report(report)


@pytest.mark.parametrize(
    "overrides",
    [
        {"normalizer_versions": ("v2", "v1")},
        {"normalizer_versions": ("v1", "v1")},
        {"normalizer_versions": ("",)},
        {"normalizer_versions": ["v1"]},
        {"invalid_targets": -1},
        {"invalid_targets": 6},
        {"invalid_targets": True},
    ],
)
def test_nba_summary_rejects_invalid_provenance(overrides):
    values = dict(
        provider="provider", start=START, end=END,
        evaluated=1, skipped=5, mean_absolute_error=1.0,
        root_mean_squared_error=1.0, games=(),
        normalizer_versions=("v1",), invalid_targets=1,
    )
    values.update(overrides)
    with pytest.raises(ValueError):
        summarize_nba_report(NBAWalkForwardReport(**values))


@pytest.mark.parametrize(
    "overrides",
    [
        {"data_sources": ("manual",)},
        {"data_sources": ("api_football", "api_football")},
        {"data_sources": ["api_football"]},
        {"data_sources": ("",)},
        {"availability_policy": "updated_at_only"},
    ],
)
def test_soccer_summary_rejects_unverified_data_provenance(overrides):
    values = dict(
        league="Premier League", start=START, end=END,
        evaluated=1, skipped=0, mean_brier=0.5, mean_log_loss=1.0,
        fixtures=(), engine_version="soc-xg-v1",
        data_sources=("api_football",),
        availability_policy="final_match_and_both_team_stats_date_and_updated_at_before_target_kickoff",
    )
    values.update(overrides)
    with pytest.raises(ValueError):
        summarize_soccer_report(SoccerWalkForwardReport(**values))


def test_soccer_summary_rejects_invalid_target_count():
    report = SoccerWalkForwardReport(
        league="Premier League", start=START, end=END,
        evaluated=1, skipped=2, mean_brier=0.5, mean_log_loss=1.0,
        fixtures=(), invalid_targets=3,
    )
    with pytest.raises(ValueError, match="invalid_targets"):
        summarize_soccer_report(report)
