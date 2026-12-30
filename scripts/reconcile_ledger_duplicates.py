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
        # Keep the earliest registration and its immutable prediction fields,
        # but carry forward the newest closing-line snapshot from later
        # registrations. The close is explicitly mutable; the hash, pick,
        # probability and registration timestamp remain those of the original.
        canonical_entry = dict(first)
        latest_close_entry = max(
            entries,
            key=lambda item: str((item.get("close") or {}).get("at", "")),
        )
        first_close_at = str((first.get("close") or {}).get("at", ""))
        latest_close_at = str((latest_close_entry.get("close") or {}).get("at", ""))
        if latest_close_at > first_close_at:
            canonical_entry["close"] = dict(latest_close_entry["close"])
        canonical.append(canonical_entry)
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


def _merge_quarantine_rows(
    month: str,
    canonical: list[dict],
    existing_rows: list[dict],
    new_rows: list[dict],
) -> tuple[list[dict], list[dict]]:
    canonical_by_id = {entry["id"]: entry for entry in canonical}
    by_hash: dict[str, dict] = {}

    for item in [*existing_rows, *new_rows]:
        if not isinstance(item, dict) or not isinstance(item.get("entry"), dict):
            raise ValueError("invalid existing quarantine row")
        entry = item["entry"]
        ledger.validate_entry(entry, month)
        meta = item.get("duplicate_of")
        original = canonical_by_id.get(entry["id"])
        if (
            not isinstance(meta, dict)
            or meta.get("id") != entry["id"]
            or original is None
            or meta.get("hash") != original["hash"]
            or meta.get("registered_at") != original["registered_at"]
            or entry["hash"] == original["hash"]
            or (str(entry.get("registered_at", "")), entry["hash"])
            <= (str(original.get("registered_at", "")), original["hash"])
        ):
            raise ValueError("quarantine row does not match current canonical registration: " + entry["id"])
        if entry.get("stake") != 0 or (entry.get("result") or {}).get("status") != "pendiente":
            raise ValueError("only pending zero-stake duplicates may be quarantined: " + entry["id"])
        digest = entry["hash"]
        previous = by_hash.get(digest)
        if previous is not None and previous != item:
            raise ValueError("conflicting quarantine rows share hash: " + digest)
        by_hash[digest] = item

    merged = sorted(
        by_hash.values(),
        key=lambda item: (
            item["entry"]["id"],
            str(item["entry"].get("registered_at", "")),
            item["entry"]["hash"],
        ),
    )
    grouped: dict[str, list[str]] = {}
    for item in merged:
        grouped.setdefault(item["entry"]["id"], []).append(item["entry"]["hash"])
    manifest = [
        {
            "id": fixture_id,
            "canonical_hash": canonical_by_id[fixture_id]["hash"],
            "canonical_registered_at": canonical_by_id[fixture_id]["registered_at"],
            "duplicate_hashes": hashes,
        }
        for fixture_id, hashes in sorted(grouped.items())
    ]
    return merged, manifest


def apply_month(month: str) -> dict:
    canonical, archived, _manifest = inspect_month(month)
    quarantine_dir = os.path.join(ledger.DATA, "ledger_quarantine")
    os.makedirs(quarantine_dir, exist_ok=True)
    base_archive_path = os.path.join(quarantine_dir, month + "-duplicates.json")
    archive_paths = sorted(
        os.path.join(quarantine_dir, filename)
        for filename in os.listdir(quarantine_dir)
        if filename.startswith(month + "-duplicates") and filename.endswith(".json")
    )

    existing_rows: list[dict] = []
    for archive_path in archive_paths:
        with open(archive_path, "r", encoding="utf-8") as stream:
            existing = json.load(stream)
        if (
            not isinstance(existing, dict)
            or existing.get("month") != month
            or not isinstance(existing.get("entries"), list)
        ):
            raise ValueError("invalid existing quarantine archive: " + archive_path)
        existing_rows.extend(existing["entries"])

    if not archived and not existing_rows:
        return {"month": month, "canonical": len(canonical), "duplicates": 0}

    existing_hashes = [item.get("entry", {}).get("hash") for item in existing_rows]
    if len(existing_hashes) != len(set(existing_hashes)):
        raise ValueError("duplicate hash already appears across quarantine shards: " + month)

    merged, manifest = _merge_quarantine_rows(month, canonical, existing_rows, archived)
    new_rows = [
        item for item in archived
        if item["entry"]["hash"] not in set(existing_hashes)
    ]

    if len(merged) <= 1000 and not any(path != base_archive_path for path in archive_paths):
        # Keep the original single-file layout for small, unsharded archives.
        archive = {
            "month": month,
            "reason": "Repeated future-month registrations before the ledger preloaded all slate months.",
            "policy": "Keep the earliest registered_at entry; preserve every later pending zero-stake duplicate here.",
            "canonical_count": len(canonical),
            "duplicate_count": len(merged),
            "groups": manifest,
            "entries": merged,
        }
        ledger.atomic_write(
            base_archive_path,
            json.dumps(archive, ensure_ascii=False, separators=(",", ":")) + chr(10),
        )
    elif new_rows:
        # Large historical archives are append-only shards so a small delta never
        # requires rewriting a multi-megabyte quarantine file.
        shard_rows, shard_manifest = _merge_quarantine_rows(month, canonical, [], new_rows)
        index = 1
        while True:
            shard_path = os.path.join(
                quarantine_dir, f"{month}-duplicates-extra-{index:03d}.json"
            )
            if not os.path.exists(shard_path):
                break
            index += 1
        archive = {
            "month": month,
            "reason": "Additional duplicate registrations preserved in an append-only quarantine shard.",
            "policy": "Keep the earliest registered_at entry; preserve every later pending zero-stake duplicate here.",
            "canonical_count": len(canonical),
            "duplicate_count": len(shard_rows),
            "groups": shard_manifest,
            "entries": shard_rows,
        }
        ledger.atomic_write(
            shard_path,
            json.dumps(archive, ensure_ascii=False, separators=(",", ":")) + chr(10),
        )

    if archived:
        ledger.save_month(month, canonical)

    all_entries: list[dict] = []
    for filename in sorted(os.listdir(ledger.LED)):
        if not filename.endswith(".json"):
            continue
        current_month = filename[:-5]
        entries = ledger.load_month(current_month)
        all_entries.extend(entries)
    now = dt.datetime.now(dt.timezone.utc)
    ledger.atomic_write(
        os.path.join(ledger.DATA, "ledger_summary.json"),
        json.dumps(ledger.summary(all_entries, now), ensure_ascii=False, indent=1) + chr(10),
    )
    return {
        "month": month,
        "canonical": len(canonical),
        "duplicates": len(merged),
        "archive_shards": len(archive_paths) + (1 if new_rows and len(merged) > 1000 else 0),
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
