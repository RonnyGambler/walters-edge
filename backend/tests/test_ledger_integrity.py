"""Fail-closed parsing tests for the public betting ledgers."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("wolfedge_ledger", ROOT / "scripts" / "ledger.py")
ledger = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ledger)


def test_jload_uses_default_only_when_file_is_missing(tmp_path):
    default = {"entries": []}
    assert ledger.jload(tmp_path / "missing.json", default) is default


def test_jload_rejects_existing_malformed_json(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text('{"entries": [}', encoding="utf-8")
    with pytest.raises(ValueError, match="JSON inválido"):
        ledger.jload(path, {"entries": []})


def test_load_month_rejects_invalid_schema_without_replacing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, "LED", str(tmp_path))
    path = tmp_path / "2026-12.json"
    original = '{"month":"2026-12","entries":{}}'
    path.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError, match="Formato de ledger mensual inválido"):
        ledger.load_month("2026-12")
    assert path.read_text(encoding="utf-8") == original


def test_atomic_ledger_write_preserves_previous_file_if_replace_fails(tmp_path, monkeypatch):
    path = tmp_path / "ledger.json"
    path.write_text('{"entries":[]}', encoding="utf-8")

    def fail_replace(source, destination):
        raise OSError("simulated filesystem failure")

    monkeypatch.setattr(ledger.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated filesystem failure"):
        ledger.atomic_write(str(path), '{"entries":[1]}')

    assert path.read_text(encoding="utf-8") == '{"entries":[]}'
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []


def test_month_loader_validates_committed_hashes_and_paper_stake():
    entries = ledger.load_month("2026-12")
    assert entries
    assert all(entry["stake"] == 0 for entry in entries)


def test_month_loader_rejects_duplicate_fixture_ids(tmp_path, monkeypatch):
    sample = next(entry for entry in ledger.load_month("2026-12") if entry.get("line_home") is not None)
    monkeypatch.setattr(ledger, "LED", str(tmp_path))
    path = tmp_path / "2026-12.json"
    path.write_text(
        __import__("json").dumps({"month": "2026-12", "entries": [sample, sample]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="ID duplicado"):
        ledger.load_month("2026-12")


def test_entry_loader_rejects_tampered_immutable_prediction_hash():
    sample = dict(next(entry for entry in ledger.load_month("2026-12") if entry.get("line_home") is not None))
    sample["line_home"] = float(sample["line_home"]) + 1
    with pytest.raises(ValueError, match="Hash de ledger inválido"):
        ledger.validate_entry(sample, "2026-12")


def test_month_loader_rejects_path_traversal_month_names():
    with pytest.raises(ValueError, match="Mes de ledger inválido"):
        ledger.load_month("../2026-12")
