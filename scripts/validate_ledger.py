#!/usr/bin/env python3
"""Read-only validation of every committed monthly paper-ledger artifact."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import ledger  # noqa: E402


def main() -> int:
    seen: dict[str, str] = {}
    total = 0
    month_count = 0
    for filename in sorted(os.listdir(ledger.LED)):
        if not filename.endswith(".json"):
            continue
        month = filename[:-5]
        entries = ledger.load_month(month)
        month_count += 1
        for entry in entries:
            previous = seen.get(entry["id"])
            if previous is not None:
                raise ValueError(
                    "duplicate fixture ID across ledger months: "
                    f"{entry['id']} in {previous} and {month}"
                )
            seen[entry["id"]] = month
        total += len(entries)
    quarantine_dir = os.path.join(ledger.DATA, "ledger_quarantine")
    archived_total = 0
    if os.path.isdir(quarantine_dir):
        for filename in sorted(os.listdir(quarantine_dir)):
            if not filename.endswith("-duplicates.json"):
                continue
            path = os.path.join(quarantine_dir, filename)
            with open(path, "r", encoding="utf-8") as stream:
                archive = __import__("json").load(stream)
            month = ledger.validate_month_name(archive.get("month"))
            canonical = {
                entry["id"]: entry for entry in ledger.load_month(month)
            }
            rows = archive.get("entries")
            if not isinstance(rows, list) or archive.get("duplicate_count") != len(rows):
                raise ValueError("invalid duplicate quarantine count: " + path)
            grouped: dict[str, list[str]] = {}
            for item in rows:
                if not isinstance(item, dict) or not isinstance(item.get("entry"), dict):
                    raise ValueError("invalid quarantined ledger row: " + path)
                entry = item["entry"]
                ledger.validate_entry(entry, month)
                meta = item.get("duplicate_of") or {}
                original = canonical.get(entry["id"])
                if (
                    entry.get("result", {}).get("status") != "pendiente"
                    or meta.get("id") != entry["id"]
                    or original is None
                    or meta.get("hash") != original["hash"]
                ):
                    raise ValueError("quarantined duplicate is not linked to a pending canonical entry: " + entry["id"])
                grouped.setdefault(entry["id"], []).append(entry["hash"])
                archived_total += 1
            manifest = {
                group["id"]: group.get("duplicate_hashes")
                for group in archive.get("groups", [])
            }
            if manifest != grouped or archive.get("canonical_count") != len(canonical):
                raise ValueError("quarantine manifest mismatch: " + path)
    print(
        f"Ledger integrity OK: {total} unique entries across {month_count} months; "
        f"{archived_total} pending duplicates preserved in quarantine."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
