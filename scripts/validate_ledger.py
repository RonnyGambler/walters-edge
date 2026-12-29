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
    print(f"Ledger integrity OK: {total} unique entries across {month_count} months.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
