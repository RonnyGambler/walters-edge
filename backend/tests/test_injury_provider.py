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
