#!/usr/bin/env python3
"""Read-only validation of every committed monthly paper-ledger artifact."""
from __future__ import annotations

import csv
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import ledger  # noqa: E402


def validate_csv(month: str, entries: list[dict]) -> None:
    path = ledger.mpath(month, "csv")
    with open(path, "r", encoding="utf-8", newline="") as stream:
        actual = list(csv.reader(stream))

    expected_buffer = io.StringIO(newline="")
    writer = csv.writer(expected_buffer)
    writer.writerow(ledger.FIELDS)
    for entry in entries:
        result = entry.get("result") or {}
        writer.writerow([
            entry["id"], entry["sport"], entry["league"], entry["date"],
            entry["time"], entry["home"], entry["away"], entry["tier"],
            entry["side"], entry["pick"], entry["line_home"],
            entry["line_source"], entry.get("p_raw"), entry.get("edge_pct"),
            entry.get("delta"), entry["stake"], entry["registered_at"],
            (entry.get("close") or {}).get("line_home"), result.get("status"),
            result.get("score"), result.get("units"), result.get("clv_pts"),
            "+".join(result.get("sources") or []), entry["hash"],
        ])
    expected = list(csv.reader(io.StringIO(expected_buffer.getvalue(), newline="")))

    if actual != expected:
        limit = min(len(actual), len(expected))
        mismatch = next(
            (index for index in range(limit) if actual[index] != expected[index]),
            limit,
        )
        raise ValueError(
            f"ledger JSON/CSV mismatch in {month} at row {mismatch + 1} "
            f"(actual rows={len(actual)}, expected rows={len(expected)})"
        )


def validate_quarantine_archive(
    path: str,
    filename: str,
    archive: dict,
    canonical: dict[str, dict],
    canonical_hashes: set[str],
    seen_archive_hashes: dict[str, str],
) -> int:
    month = ledger.validate_month_name(archive.get("month"))
    if not filename.startswith(month + "-duplicates") or not filename.endswith(".json"):
        raise ValueError("quarantine filename/month mismatch: " + path)
    if not isinstance(archive.get("entries"), list):
        raise ValueError("invalid quarantine entries: " + path)
    rows = archive["entries"]
    if archive.get("duplicate_count") != len(rows):
        raise ValueError("invalid duplicate quarantine count: " + path)
    canonical_count = archive.get("canonical_count")
    if type(canonical_count) is not int or canonical_count < 1 or canonical_count > len(canonical):
        raise ValueError("invalid quarantine canonical count: " + path)
    groups: dict[str, list[str]] = {}
    for item in rows:
        if not isinstance(item, dict) or not isinstance(item.get("entry"), dict):
            raise ValueError("invalid quarantined ledger row: " + path)
        entry = item["entry"]
        ledger.validate_entry(entry, month)
        meta = item.get("duplicate_of")
        original = canonical.get(entry["id"])
        ordering = (str(entry.get("registered_at", "")), str(entry["hash"]))
        canonical_ordering = (
            str(original.get("registered_at", "")),
            str(original.get("hash", "")),
        ) if original else None
        if (
            not isinstance(meta, dict)
            or entry.get("stake") != 0
            or entry.get("result", {}).get("status") != "pendiente"
            or meta.get("id") != entry["id"]
            or original is None
            or meta.get("hash") != original["hash"]
            or meta.get("registered_at") != original["registered_at"]
            or entry["hash"] == original["hash"]
            or ordering <= canonical_ordering
            or entry["hash"] in canonical_hashes
        ):
            raise ValueError(
                "quarantined row is not a later pending zero-stake duplicate of its canonical entry: "
                + entry["id"]
            )
        previous = seen_archive_hashes.get(entry["hash"])
        if previous is not None:
            raise ValueError(
                "duplicate quarantine hash appears more than once: "
                + entry["hash"] + " in " + previous + " and " + path
            )
        seen_archive_hashes[entry["hash"]] = path
        groups.setdefault(entry["id"], []).append(entry["hash"])

    declared_groups = archive.get("groups")
    if not isinstance(declared_groups, list):
        raise ValueError("invalid quarantine groups: " + path)
    if len(declared_groups) > canonical_count:
        raise ValueError("quarantine groups exceed declared canonical count: " + path)
    manifest: dict[str, list[str]] = {}
    for group in declared_groups:
        if not isinstance(group, dict) or not isinstance(group.get("id"), str):
            raise ValueError("invalid quarantine manifest group: " + path)
        if group["id"] in manifest:
            raise ValueError("duplicate quarantine manifest group: " + group["id"])
        original = canonical.get(group["id"])
        if (
            original is None
            or group.get("canonical_hash") != original["hash"]
            or group.get("canonical_registered_at") != original["registered_at"]
            or not isinstance(group.get("duplicate_hashes"), list)
        ):
            raise ValueError("quarantine manifest canonical link mismatch: " + group["id"])
        manifest[group["id"]] = group["duplicate_hashes"]
    if manifest != groups:
        raise ValueError("quarantine manifest mismatch: " + path)
    return len(rows)


def main() -> int:
    seen: dict[str, str] = {}
    canonical_hashes: set[str] = set()
    canonical_by_month: dict[str, dict[str, dict]] = {}
    total = 0
    month_count = 0
    for filename in sorted(os.listdir(ledger.LED)):
        if not filename.endswith(".json"):
            continue
        month = filename[:-5]
        entries = ledger.load_month(month)
        validate_csv(month, entries)
        month_count += 1
        canonical_by_month[month] = {entry["id"]: entry for entry in entries}
        for entry in entries:
            previous = seen.get(entry["id"])
            if previous is not None:
                raise ValueError(
                    "duplicate fixture ID across ledger months: "
                    f"{entry['id']} in {previous} and {month}"
                )
            seen[entry["id"]] = month
            if entry["hash"] in canonical_hashes:
                raise ValueError("canonical ledger hash appears more than once: " + entry["hash"])
            canonical_hashes.add(entry["hash"])
        total += len(entries)

    quarantine_dir = os.path.join(ledger.DATA, "ledger_quarantine")
    archived_total = 0
    seen_archive_hashes: dict[str, str] = {}
    if os.path.isdir(quarantine_dir):
        for filename in sorted(os.listdir(quarantine_dir)):
            if not filename.endswith(".json") or "-duplicates" not in filename:
                continue
            path = os.path.join(quarantine_dir, filename)
            with open(path, "r", encoding="utf-8") as stream:
                archive = json.load(stream)
            if not isinstance(archive, dict):
                raise ValueError("invalid quarantine archive object: " + path)
            month = ledger.validate_month_name(archive.get("month"))
            canonical = canonical_by_month.get(month)
            if canonical is None:
                raise ValueError("quarantine archive has no matching canonical month: " + path)
            archived_total += validate_quarantine_archive(
                path, filename, archive, canonical, canonical_hashes, seen_archive_hashes
            )

    print(
        f"Ledger integrity OK: {total} unique entries across {month_count} months; "
        f"{archived_total} pending duplicates preserved in quarantine; JSON/CSV parity verified."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
