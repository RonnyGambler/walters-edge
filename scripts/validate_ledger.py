#!/usr/bin/env python3
"""Read-only validation of every committed monthly paper-ledger artifact."""
from __future__ import annotations

import csv
import io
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


def main() -> int:
    seen: dict[str, str] = {}
    total = 0
    month_count = 0
    for filename in sorted(os.listdir(ledger.LED)):
        if not filename.endswith(".json"):
            continue
        month = filename[:-5]
        entries = ledger.load_month(month)
        validate_csv(month, entries)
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
        f"{archived_total} pending duplicates preserved in quarantine; JSON/CSV parity verified."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
