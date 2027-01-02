import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from app.ingest.base import ProviderUnavailable
from app.providers.http_clients import Base


class MemoryStore:
    def __init__(self):
        self.data = {}
        self.reads = 0
        self.writes = 0

    def get(self, key):
        self.reads += 1
        return self.data.get(key)

    def set(self, key, value, ttl=0):
        self.writes += 1
        self.data[key] = value


class FakeResponse:
    status_code = 200
    text = ""

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeAsyncClient:
    def __init__(self, payload=None):
        self.payload = payload or {"response": [{"id": 1}]}
        self.calls = []

    async def get(self, url, params=None, headers=None):
        self.calls.append((url, params, headers))
        return FakeResponse(self.payload)


class FakeClient(Base):
    name = "fake_provider"
    base = "https://provider.invalid"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.spend_calls = 0

    def spend(self, path=None, params=None, kind=None):
        self.spend_calls += 1
        return True


def allow(revision="r1", catalog="catalog-v1"):
    return lambda **kwargs: SimpleNamespace(
        eligible=True,
        source_id="source-1",
        catalog_version=catalog,
        contract_revision=revision,
        reasons=(),
    )


def test_missing_gate_blocks_before_cache_read_budget_or_http():
    store = MemoryStore()
    http = FakeAsyncClient()
    client = FakeClient(cache=(store.get, store.set), client=http)

    with pytest.raises(ProviderUnavailable, match="gate is not configured"):
        asyncio.run(client.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))

    assert store.reads == 0
    assert store.writes == 0
    assert client.spend_calls == 0
    assert http.calls == []


def test_denied_gate_blocks_before_cache_read_budget_or_http():
    store = MemoryStore()
    http = FakeAsyncClient()
    deny = lambda **kwargs: SimpleNamespace(eligible=False, reasons=("betting_rights_unknown",))
    client = FakeClient(cache=(store.get, store.set), client=http, source_gate=deny)

    with pytest.raises(ProviderUnavailable, match="not eligible"):
        asyncio.run(client.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))

    assert store.reads == 0
    assert client.spend_calls == 0
    assert http.calls == []


def test_authorized_request_caches_payload_with_source_provenance():
    store = MemoryStore()
    http = FakeAsyncClient()
    client = FakeClient(
        cache=(store.get, store.set), client=http,
        source_gate=allow(),
    )

    first = asyncio.run(client.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))
    second = asyncio.run(client.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))

    assert first == {"response": [{"id": 1}]}
    assert second == first
    assert len(http.calls) == 1
    assert client.spend_calls == 1
    stored = next(iter(store.data.values()))
    assert stored["__wolfedge_source_cache_v1__"] == {
        "source_id": "source-1",
        "catalog_version": "catalog-v1",
        "contract_revision": "r1",
    }
    assert stored["payload"] == first


def test_contract_revision_change_rejects_cache_and_refetches():
    store = MemoryStore()
    first_http = FakeAsyncClient({"response": [{"id": 1}]})
    first = FakeClient(cache=(store.get, store.set), client=first_http, source_gate=allow("r1"))
    asyncio.run(first.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))

    second_http = FakeAsyncClient({"response": [{"id": 2}]})
    second = FakeClient(cache=(store.get, store.set), client=second_http, source_gate=allow("r2"))
    result = asyncio.run(second.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))

    assert result == {"response": [{"id": 2}]}
    assert len(second_http.calls) == 1
    assert second.spend_calls == 1
    stored = next(iter(store.data.values()))
    assert stored["__wolfedge_source_cache_v1__"]["contract_revision"] == "r2"


def test_legacy_unscoped_cache_entry_is_not_served():
    store = MemoryStore()
    params = {"date": "2027-01-02"}
    digest = hashlib.sha256(
        json.dumps({"path": "/fixtures", "params": params}, sort_keys=True,
                   default=str, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    store.data[f"http:fake_provider:{digest}"] = {"response": [{"id": "legacy"}]}
    http = FakeAsyncClient({"response": [{"id": "fresh"}]})
    client = FakeClient(cache=(store.get, store.set), client=http, source_gate=allow())

    result = asyncio.run(client.get_typed("/fixtures", params, "fixtures"))

    assert result == {"response": [{"id": "fresh"}]}
    assert len(http.calls) == 1


def test_gate_exception_fails_closed():
    store = MemoryStore()
    http = FakeAsyncClient()

    def broken_gate(**kwargs):
        raise RuntimeError("resolver unavailable")

    client = FakeClient(cache=(store.get, store.set), client=http, source_gate=broken_gate)
    with pytest.raises(ProviderUnavailable, match="eligibility check failed"):
        asyncio.run(client.get_typed("/fixtures", {"date": "2027-01-02"}, "fixtures"))

    assert store.reads == 0
    assert client.spend_calls == 0
    assert http.calls == []
