from types import SimpleNamespace

from app.config import settings
from app.ingest import scraper


def test_scraper_without_source_gate_skips_before_robots_or_browser(monkeypatch):
    monkeypatch.setattr(settings, "scrape_enabled", True)
    monkeypatch.setattr(settings, "scrape_targets", '{"Example FC":["https://news.example/story"]}')
    robots = []
    monkeypatch.setattr(scraper, "_allowed", lambda url: robots.append(url) or True)

    assert scraper.scrape_headlines("Example FC") == []
    assert robots == []


def test_scraper_denied_target_skips_before_robots_or_browser(monkeypatch):
    monkeypatch.setattr(settings, "scrape_enabled", True)
    monkeypatch.setattr(settings, "scrape_targets", '{"Example FC":["https://news.example/story"]}')
    robots = []
    calls = []

    def deny(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            eligible=False, source_id="source", catalog_version="catalog",
            contract_revision="revision", reasons=("commercial_rights_unknown",),
        )

    monkeypatch.setattr(scraper, "_allowed", lambda url: robots.append(url) or True)

    assert scraper.scrape_headlines("Example FC", source_gate=deny) == []
    assert calls[0]["category"] == "news"
    assert calls[0]["endpoint"] == "https://news.example/story"
    assert calls[0]["params"] == {"team": "Example FC", "host": "news.example"}
    assert robots == []


def test_scraper_authorizes_exact_target_before_robots(monkeypatch):
    monkeypatch.setattr(settings, "scrape_enabled", True)
    monkeypatch.setattr(settings, "scrape_targets", '{"Example FC":["https://news.example/story"]}')
    calls, robots = [], []

    def allow(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            eligible=True, source_id="source", catalog_version="catalog",
            contract_revision="revision", reasons=(),
        )

    monkeypatch.setattr(scraper, "_allowed", lambda url: robots.append(url) or False)

    assert scraper.scrape_headlines("Example FC", source_gate=allow) == []
    assert calls[0]["endpoint"] == "https://news.example/story"
    assert robots == ["https://news.example/story"]


def test_scraper_rejects_non_http_targets_before_source_gate(monkeypatch):
    monkeypatch.setattr(settings, "scrape_enabled", True)
    monkeypatch.setattr(settings, "scrape_targets", '{"Example FC":["file:///etc/passwd","javascript:alert(1)"]}')
    calls = []
    monkeypatch.setattr(scraper, "_allowed", lambda url: (_ for _ in ()).throw(AssertionError("robots should not run")))

    def allow(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            eligible=True, source_id="source", catalog_version="catalog",
            contract_revision="revision", reasons=(),
        )

    assert scraper.scrape_headlines("Example FC", source_gate=allow) == []
    assert calls == []
