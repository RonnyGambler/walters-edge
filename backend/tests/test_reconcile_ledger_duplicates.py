"""Incremental and idempotent duplicate-quarantine tests."""
import copy
import datetime as dt
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LEDGER_SPEC = importlib.util.spec_from_file_location("wolfedge_ledger", ROOT / "scripts" / "ledger.py")
ledger = importlib.util.module_from_spec(LEDGER_SPEC)
sys.modules["ledger"] = ledger
LEDGER_SPEC.loader.exec_module(ledger)

RECONCILE_SPEC = importlib.util.spec_from_file_location(
    "wolfedge_reconcile", ROOT / "scripts" / "reconcile_ledger_duplicates.py"
)
reconcile = importlib.util.module_from_spec(RECONCILE_SPEC)
RECONCILE_SPEC.loader.exec_module(reconcile)


def _with_registration(sample, registered_at):
    entry = copy.deepcopy(sample)
    entry["registered_at"] = registered_at
    fields = (
        "id", "registered_at", "side", "line_home", "p_raw", "delta",
        "margin", "rating_h", "rating_v", "flags", "missing", "engine",
    )
    entry["hash"] = hashlib.sha256(
        json.dumps({key: entry.get(key) for key in fields}, sort_keys=True).encode()
    ).hexdigest()[:16]
    ledger.validate_entry(entry, "2026-12")
    return entry


def test_apply_month_merges_existing_quarantine_and_is_idempotent(tmp_path, monkeypatch):
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0 and entry.get("result", {}).get("status") == "pendiente"
    )
    ledger_dir = tmp_path / "ledger"
    data_dir = tmp_path / "data"
    quarantine_dir = data_dir / "ledger_quarantine"
    ledger_dir.mkdir()
    quarantine_dir.mkdir(parents=True)
    monkeypatch.setattr(ledger, "LED", str(ledger_dir))
    monkeypatch.setattr(ledger, "DATA", str(data_dir))

    canonical = copy.deepcopy(sample)
    registered = dt.datetime.strptime(sample["registered_at"], "%Y-%m-%dT%H:%M:%SZ")
    duplicate_one = _with_registration(
        sample, (registered + dt.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    duplicate_two = _with_registration(
        sample, (registered + dt.timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )

    (ledger_dir / "2026-12.json").write_text(
        json.dumps({"month": "2026-12", "entries": [canonical, duplicate_one, duplicate_two]}),
        encoding="utf-8",
    )
    archive_path = quarantine_dir / "2026-12-duplicates.json"
    archive_path.write_text(
        json.dumps({
            "month": "2026-12",
            "canonical_count": 1,
            "duplicate_count": 1,
            "groups": [{
                "id": canonical["id"],
                "canonical_hash": canonical["hash"],
                "canonical_registered_at": canonical["registered_at"],
                "duplicate_hashes": [duplicate_one["hash"]],
            }],
            "entries": [{
                "duplicate_of": {
                    "id": canonical["id"],
                    "hash": canonical["hash"],
                    "registered_at": canonical["registered_at"],
                },
                "entry": duplicate_one,
            }],
        }),
        encoding="utf-8",
    )

    first = reconcile.apply_month("2026-12")
    clean_entries = ledger.load_month("2026-12")
    archive = json.loads(archive_path.read_text(encoding="utf-8"))

    assert first["canonical"] == 1
    assert first["duplicates"] == 2
    assert len(clean_entries) == 1
    assert clean_entries[0]["hash"] == canonical["hash"]
    assert archive["duplicate_count"] == 2
    assert {row["entry"]["hash"] for row in archive["entries"]} == {
        duplicate_one["hash"], duplicate_two["hash"]
    }
    assert (data_dir / "ledger_summary.json").exists()

    second = reconcile.apply_month("2026-12")
    archive_after_retry = json.loads(archive_path.read_text(encoding="utf-8"))
    assert second["duplicates"] == 2
    assert archive_after_retry["duplicate_count"] == 2
    assert len(archive_after_retry["entries"]) == 2



def test_apply_month_writes_append_only_shard_for_large_archive(tmp_path, monkeypatch):
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0
        and entry.get("result", {}).get("status") == "pendiente"
    )
    ledger_dir = tmp_path / "ledger"
    data_dir = tmp_path / "data"
    quarantine_dir = data_dir / "ledger_quarantine"
    ledger_dir.mkdir()
    quarantine_dir.mkdir(parents=True)
    monkeypatch.setattr(ledger, "LED", str(ledger_dir))
    monkeypatch.setattr(ledger, "DATA", str(data_dir))

    canonical = copy.deepcopy(sample)
    registered = dt.datetime.strptime(sample["registered_at"], "%Y-%m-%dT%H:%M:%SZ")
    duplicates = [
        _with_registration(
            sample,
            (registered + dt.timedelta(minutes=index)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        for index in range(1, 1002)
    ]
    (ledger_dir / "2026-12.json").write_text(
        json.dumps({"month": "2026-12", "entries": [canonical, *duplicates]}),
        encoding="utf-8",
    )
    existing_rows = [{
        "duplicate_of": {
            "id": canonical["id"],
            "hash": canonical["hash"],
            "registered_at": canonical["registered_at"],
        },
        "entry": entry,
    } for entry in duplicates[:-1]]
    base_path = quarantine_dir / "2026-12-duplicates.json"
    base_path.write_text(json.dumps({
        "month": "2026-12",
        "canonical_count": 1,
        "duplicate_count": len(existing_rows),
        "groups": [{
            "id": canonical["id"],
            "canonical_hash": canonical["hash"],
            "canonical_registered_at": canonical["registered_at"],
            "duplicate_hashes": [row["entry"]["hash"] for row in existing_rows],
        }],
        "entries": existing_rows,
    }), encoding="utf-8")

    result = reconcile.apply_month("2026-12")
    shard_path = quarantine_dir / "2026-12-duplicates-extra-001.json"
    shard = json.loads(shard_path.read_text(encoding="utf-8"))
    base_after = json.loads(base_path.read_text(encoding="utf-8"))

    assert result["duplicates"] == 1001
    assert base_after["duplicate_count"] == 1000
    assert shard["duplicate_count"] == 1
    assert len(ledger.load_month("2026-12")) == 1

    retry = reconcile.apply_month("2026-12")
    assert retry["duplicates"] == 1001
    assert json.loads(shard_path.read_text(encoding="utf-8"))["duplicate_count"] == 1


def test_quarantine_merge_rejects_changed_canonical_identity():
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0 and entry.get("result", {}).get("status") == "pendiente"
    )
    duplicate = _with_registration(sample, "2026-12-29T00:00:00Z")
    row = {
        "duplicate_of": {
            "id": sample["id"],
            "hash": "0000000000000000",
            "registered_at": sample["registered_at"],
        },
        "entry": duplicate,
    }
    with pytest.raises(ValueError, match="current canonical registration"):
        reconcile._merge_quarantine_rows("2026-12", [sample], [row], [])


VALIDATE_SPEC = importlib.util.spec_from_file_location(
    "wolfedge_validate_ledger", ROOT / "scripts" / "validate_ledger.py"
)
validate_ledger = importlib.util.module_from_spec(VALIDATE_SPEC)
VALIDATE_SPEC.loader.exec_module(validate_ledger)


def test_validate_csv_rejects_rows_that_diverge_from_monthly_json(tmp_path, monkeypatch):
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0 and entry.get("result", {}).get("status") == "pendiente"
    )
    monkeypatch.setattr(ledger, "LED", str(tmp_path))
    ledger.save_month("2026-12", [copy.deepcopy(sample)])
    validate_ledger.validate_csv("2026-12", [sample])

    csv_path = tmp_path / "2026-12.csv"
    csv_path.write_text(csv_path.read_text(encoding="utf-8") + "tampered,row\n", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON/CSV mismatch"):
        validate_ledger.validate_csv("2026-12", [sample])


def test_quarantine_merge_rejects_canonical_entry_as_its_own_duplicate():
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0 and entry.get("result", {}).get("status") == "pendiente"
    )
    row = {
        "duplicate_of": {
            "id": sample["id"],
            "hash": sample["hash"],
            "registered_at": sample["registered_at"],
        },
        "entry": copy.deepcopy(sample),
    }
    with pytest.raises(ValueError, match="current canonical registration"):
        reconcile._merge_quarantine_rows("2026-12", [sample], [], [row])


def test_quarantine_validator_rejects_canonical_row_in_archive():
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0 and entry.get("result", {}).get("status") == "pendiente"
    )
    row = {
        "duplicate_of": {
            "id": sample["id"],
            "hash": sample["hash"],
            "registered_at": sample["registered_at"],
        },
        "entry": copy.deepcopy(sample),
    }
    archive = {
        "month": "2026-12",
        "canonical_count": 1,
        "duplicate_count": 1,
        "groups": [{
            "id": sample["id"],
            "canonical_hash": sample["hash"],
            "canonical_registered_at": sample["registered_at"],
            "duplicate_hashes": [sample["hash"]],
        }],
        "entries": [row],
    }
    with pytest.raises(ValueError, match="later pending zero-stake duplicate"):
        validate_ledger.validate_quarantine_archive(
            "2026-12-duplicates.json",
            "2026-12-duplicates.json",
            archive,
            {sample["id"]: sample},
            {sample["hash"]},
            {},
        )



def test_quarantine_validator_accepts_append_only_shard_filename():
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0
        and entry.get("result", {}).get("status") == "pendiente"
    )
    registered = dt.datetime.strptime(sample["registered_at"], "%Y-%m-%dT%H:%M:%SZ")
    duplicate = _with_registration(
        sample, (registered + dt.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    row = {
        "duplicate_of": {
            "id": sample["id"],
            "hash": sample["hash"],
            "registered_at": sample["registered_at"],
        },
        "entry": duplicate,
    }
    archive = {
        "month": "2026-12",
        "canonical_count": 1,
        "duplicate_count": 1,
        "groups": [{
            "id": sample["id"],
            "canonical_hash": sample["hash"],
            "canonical_registered_at": sample["registered_at"],
            "duplicate_hashes": [duplicate["hash"]],
        }],
        "entries": [row],
    }
    assert validate_ledger.validate_quarantine_archive(
        "2026-12-duplicates-extra-001.json",
        "2026-12-duplicates-extra-001.json",
        archive,
        {sample["id"]: sample},
        {sample["hash"]},
        {},
    ) == 1


def test_inspect_month_keeps_earliest_prediction_and_latest_closing_line(tmp_path, monkeypatch):
    sample = next(
        entry for entry in ledger.load_month("2026-12")
        if entry.get("line_home") is not None and entry.get("stake") == 0
        and entry.get("result", {}).get("status") == "pendiente"
    )
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir()
    monkeypatch.setattr(ledger, "LED", str(ledger_dir))

    canonical = copy.deepcopy(sample)
    original_close = canonical.get("close") or {}
    base_time = dt.datetime.strptime(
        sample["registered_at"], "%Y-%m-%dT%H:%M:%SZ"
    )
    duplicate_early = _with_registration(
        sample, (base_time + dt.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    original_close_at = dt.datetime.strptime(
        original_close["at"], "%Y-%m-%dT%H:%M:%SZ"
    )
    duplicate_early["close"] = {
        "line_home": original_close.get("line_home"),
        "at": (original_close_at + dt.timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    duplicate_late = _with_registration(
        sample, (base_time + dt.timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    duplicate_late["close"] = {
        "line_home": 1.25,
        "at": (original_close_at + dt.timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    (ledger_dir / "2026-12.json").write_text(
        json.dumps({
            "month": "2026-12",
            "entries": [canonical, duplicate_early, duplicate_late],
        }),
        encoding="utf-8",
    )

    kept, archived, _manifest = reconcile.inspect_month("2026-12")

    assert len(kept) == 1
    assert len(archived) == 2
    assert kept[0]["hash"] == canonical["hash"]
    assert kept[0]["registered_at"] == canonical["registered_at"]
    assert kept[0]["close"] == duplicate_late["close"]
