"""Local injury source must not equate an empty file with a clean injury report."""
import pytest
import tests._shims  # noqa: F401

from app.ingest.base import SourceError
from app.providers.injuries.file_injuries import FileInjuryProvider
from app.ingest.injuries import FileInjuries


def test_empty_local_injury_file_is_not_reported_as_no_injuries(monkeypatch):
    monkeypatch.setattr(FileInjuries, "fetch", lambda self, **kwargs: [])
    provider = FileInjuryProvider()
    with pytest.raises(SourceError, match="no equivale"):
        provider.fetch(sport="NFL")
    assert provider.health_check() is False


def test_local_injury_provider_returns_matching_rows(monkeypatch):
    rows = [{"sport": "NFL", "team": "Example", "player": "QB One", "status": "out"}]
    monkeypatch.setattr(FileInjuries, "fetch", lambda self, **kwargs: rows)
    provider = FileInjuryProvider()
    assert provider.fetch(sport="NFL") == rows
    assert provider.health_check() is True


def test_api_football_injury_status_does_not_guess_unknown_as_out():
    from app.ingest.injuries import status_from_text

    assert status_from_text("", "") == "unknown"
    assert status_from_text("Unrecognized", "") == "unknown"
    assert status_from_text("Missing Fixture", "") == "out"
    assert status_from_text("Questionable", "Ankle") == "questionable"
    assert status_from_text("Doubtful", "Knee") == "doubtful"
    assert status_from_text("Probable", "") == "probable"

def test_soc_injury_adapter_preserves_provider_identity(monkeypatch):
    from app.ingest import injuries as injury_module

    class FakeApiFootball:
        def __init__(self, *args, **kwargs):
            pass

        def injuries_on(self, league, date):
            return [{
                "team_api_id": 39,
                "player_api_id": 8123,
                "fixture_api_id": 777,
                "league_api_id": 39,
                "season": 2026,
                "query_date": "2026-12-30",
                "team": "Example FC",
                "player": "Example Player",
                "type": "Questionable",
                "reason": "Ankle",
            }]

    monkeypatch.setattr(injury_module, "ApiFootball", FakeApiFootball)
    rows = injury_module.ApiFootballInjuries().fetch(leagues=["epl"], days=1)
    assert rows[0]["team_api_id"] == 39
    assert rows[0]["player_api_id"] == 8123
    assert rows[0]["league"] == "epl"
    assert rows[0]["league_api_id"] == 39
    assert rows[0]["season"] == 2026
    assert rows[0]["query_date"] == "2026-12-30"
    assert rows[0]["fixture_api_id"] == 777
    assert rows[0]["status_raw"] == "Questionable"
    assert rows[0]["reason_raw"] == "Ankle"
    assert rows[0]["status"] == "questionable"


def test_soc_injury_fetch_reports_preserves_empty_partial_and_error_scopes(monkeypatch):
    from app.ingest import injuries as injury_module

    class FakeApiFootball:
        def __init__(self, *args, **kwargs):
            self.calls = 0

        def injuries_on(self, league, date):
            self.calls += 1
            if self.calls == 1:
                return []
            if self.calls == 2:
                return [{
                    "team_api_id": 39,
                    "player_api_id": 8123,
                    "fixture_api_id": 777,
                    "league_api_id": 39,
                    "season": 2026,
                    "query_date": date.isoformat(),
                    "team": "Example FC",
                    "player": "Example Player",
                    "type": "Questionable",
                    "reason": "Ankle",
                }]
            raise SourceError("HTTP 429: secret provider body")

    monkeypatch.setattr(injury_module, "ApiFootball", FakeApiFootball)
    reports = injury_module.ApiFootballInjuries().fetch_reports(leagues=["epl"], days=3)

    assert len(reports) == 3
    assert reports[0]["coverage_status"] == "empty_unknown"
    assert reports[0]["result_count"] == 0
    assert reports[0]["rows"] == []
    assert reports[1]["coverage_status"] == "partial"
    assert reports[1]["result_count"] == 1
    assert reports[1]["rows"][0]["player_api_id"] == 8123
    assert reports[1]["rows"][0]["status_raw"] == "Questionable"
    assert "error" not in reports[0]
    assert "error" not in reports[1]
    assert reports[2]["coverage_status"] == "provider_error"
    assert reports[2]["result_count"] is None
    assert reports[2]["rows"] == []
    assert reports[2]["error_code"] == "HTTP_429"
    assert "error" not in reports[2]
    assert all(report["league"] == "epl" for report in reports)
    assert all(report["league_api_id"] == 39 for report in reports)
    assert all(report["season"] is not None for report in reports)
    assert len({report["query_date"] for report in reports}) == 3
    assert all("observed_at" not in report for report in reports)

    
def test_soc_injury_fetch_reports_sanitizes_malformed_provider_values(monkeypatch):
    from app.ingest import injuries as injury_module

    class FakeApiFootball:
        def __init__(self, *args, **kwargs):
            pass

        def injuries_on(self, league, date):
            return [{
                "team_api_id": 39,
                "player_api_id": 8123,
                "fixture_api_id": 777,
                "team": "Example FC",
                "player": "Example Player",
                "type": "Questionable",
                "reason": "Ankle",
            }]

    monkeypatch.setattr(injury_module, "ApiFootball", FakeApiFootball)
    monkeypatch.setattr(injury_module, "_load", lambda name, default: {"SOC": {"Example Player": "not-a-number"}})
    reports = injury_module.ApiFootballInjuries().fetch_reports(leagues=["epl"], days=1)

    assert len(reports) == 1
    assert reports[0]["coverage_status"] == "provider_error"
    assert reports[0]["error_code"] == "SOURCE_ERROR"
    assert reports[0]["rows"] == []
    assert "error" not in reports[0]
