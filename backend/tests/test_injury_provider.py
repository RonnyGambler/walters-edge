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
