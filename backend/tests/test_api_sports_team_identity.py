"""Offline tests for preserving API-Sports provider team identities."""
from app.config import settings
from types import SimpleNamespace

from app.ingest import api_sports


def allow_test_source(**kwargs):
    return SimpleNamespace(
        eligible=True, source_id="test-api-sports-source",
        catalog_version="test-catalog-v1", contract_revision="test-contract-r1", reasons=(),
    )


class FakeHttpClient:
    payload = None

    def __init__(self, *args, **kwargs):
        pass

    def get(self, path, params):
        assert path == "games"
        return self.payload


def game(home_id=161, away_id=162):
    return {
        "game": {"id": 98765, "date": {"date": "2026-12-10T00:00:00Z"}},
        "teams": {
            "home": {"id": home_id, "name": "Boston Celtics"},
            "away": {"id": away_id, "name": "Miami Heat"},
        },
        "scores": {"home": {"total": 112}, "away": {"total": 106}},
    }


def test_api_sports_nba_preserves_namespaced_team_ids(monkeypatch):
    FakeHttpClient.payload = {"response": [game()]}
    monkeypatch.setattr(api_sports, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(settings, "api_sports_key", "offline-test-key")
    rows = api_sports.ApiSports(source_gate=allow_test_source).finished_games("NBA")
    assert len(rows) == 1
    assert rows[0]["provider"] == "api_sports"
    assert rows[0]["ext_id"] == "as-NBA-98765"
    assert rows[0]["home_provider_team_id"] == "161"
    assert rows[0]["away_provider_team_id"] == "162"
    assert rows[0]["home"] == "Boston Celtics"


def test_api_sports_missing_team_ids_remain_unresolved_not_name_inferred(monkeypatch):
    FakeHttpClient.payload = {"response": [game(home_id=None, away_id=True)]}
    monkeypatch.setattr(api_sports, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(settings, "api_sports_key", "offline-test-key")
    rows = api_sports.ApiSports(source_gate=allow_test_source).finished_games("NBA")
    assert rows[0]["home_provider_team_id"] is None
    assert rows[0]["away_provider_team_id"] is None


def test_api_sports_provider_ids_are_preserved_as_strings(monkeypatch):
    FakeHttpClient.payload = {"response": [game(home_id="nba-home-1", away_id="nba-away-2")]}
    monkeypatch.setattr(api_sports, "HttpClient", FakeHttpClient)
    monkeypatch.setattr(settings, "api_sports_key", "offline-test-key")
    rows = api_sports.ApiSports(source_gate=allow_test_source).finished_games("NBA")
    assert rows[0]["home_provider_team_id"] == "nba-home-1"
    assert rows[0]["away_provider_team_id"] == "nba-away-2"
