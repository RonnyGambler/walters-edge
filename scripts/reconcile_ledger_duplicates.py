#!/usr/bin/env python3
"""Quarantine duplicate, zero-stake, still-pending paper-ledger registrations.

Dry-run is the default. --apply keeps the earliest immutable registration per
fixture and archives every later duplicate without deleting its source fields.
Settled or non-zero-stake duplicate groups are refused for manual review.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import ledger  # noqa: E402


def inspect_month(month: str) -> tuple[list[dict], list[dict], list[dict]]:
    ledger.validate_month_name(month)
    path = ledger.mpath(month)
    with open(path, "r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict) or payload.get("month") != month or not isinstance(payload.get("entries"), list):
        raise ValueError("invalid monthly ledger format: " + path)

    groups: dict[str, list[dict]] = {}
    for entry in payload["entries"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise ValueError("ledger entry has no valid ID: " + path)
        groups.setdefault(entry["id"], []).append(entry)

    canonical: list[dict] = []
    archived: list[dict] = []
    manifest: list[dict] = []
    for fixture_id, entries in groups.items():
        entries.sort(key=lambda item: (str(item.get("registered_at", "")), str(item.get("hash", ""))))
        first = entries[0]
        canonical.append(first)
        duplicates = entries[1:]
        if not duplicates:
            continue
        if any(item.get("stake") != 0 or (item.get("result") or {}).get("status") != "pendiente" for item in entries):
            raise ValueError(
                "duplicate group requires manual review because it contains a settled or staked entry: "
                + fixture_id
            )
        manifest.append({
            "id": fixture_id,
            "canonical_hash": first.get("hash"),
            "canonical_registered_at": first.get("registered_at"),
            "duplicate_hashes": [item.get("hash") for item in duplicates],
        })
        for duplicate in duplicates:
            archived.append({
                "duplicate_of": {
                    "id": fixture_id,
                    "hash": first.get("hash"),
                    "registered_at": first.get("registered_at"),
                },
                "entry": duplicate,
            })

    canonical.sort(key=lambda item: (item["kickoff_utc"], item["id"]))
    return canonical, archived, manifest


def apply_month(month: str) -> dict:
    canonical, archived, manifest = inspect_month(month)
    if not archived:
        return {"month": month, "canonical": len(canonical), "duplicates": 0}

    quarantine_dir = os.path.join(ledger.DATA, "ledger_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)
    archive_path = os.path.join(quarantine_dir, month + "-duplicates.json")
    if os.path.exists(archive_path):
        raise FileExistsError("quarantine archive already exists: " + archive_path)

    archive = {
        "month": month,
        "reason": "Repeated future-month registrations before the ledger preloaded all slate months.",
        "policy": "Keep the earliest registered_at entry; preserve every later duplicate unchanged here.",
        "canonical_count": len(canonical),
        "duplicate_count": len(archived),
        "groups": manifest,
        "entries": archived,
    }
    ledger.atomic_write(archive_path, json.dumps(archive, ensure_ascii=False, separators=(",", ":")) + "\n")
    ledger.save_month(month, canonical)

    ledger.months.clear()
    all_entries: list[dict] = []
    for filename in sorted(os.listdir(ledger.LED)):
        if not filename.endswith(".json"):
            continue
        current_month = filename[:-5]
        entries = ledger.load_month(current_month)
        ledger.months[current_month] = entries
        all_entries.extend(entries)
    now = dt.datetime.now(dt.timezone.utc)
    ledger.atomic_write(
        os.path.join(ledger.DATA, "ledger_summary.json"),
        json.dumps(ledger.summary(all_entries, now), ensure_ascii=False, indent=1) + "\n",
    )
    return {
        "month": month,
        "canonical": len(canonical),
        "duplicates": len(archived),
        "archive": os.path.relpath(archive_path, os.path.dirname(ledger.DATA)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", required=True, help="YYYY-MM month to inspect")
    parser.add_argument("--apply", action="store_true", help="quarantine pending duplicates and normalize the month")
    args = parser.parse_args()
    if args.apply:
        result = apply_month(args.month)
    else:
        canonical, archived, manifest = inspect_month(args.month)
        result = {
            "month": args.month,
            "canonical": len(canonical),
            "duplicates": len(archived),
            "groups": len(manifest),
            "apply_required": bool(archived),
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
