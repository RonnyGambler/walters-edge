# Ledger quarantine

The 2027-01 monthly ledger previously contained repeated registrations of the same future fixtures. The cause was that the scheduled ledger process loaded the current and previous months but did not preload future months present in the slate.

The primary ledger now keeps the earliest registration for each fixture and carries forward the newest closing-line snapshot. It contains 67 canonical registrations. All 3,367 later duplicate rows are preserved across the quarantine archives: the original `2027-01-duplicates.json` keeps 2,663 rows, and `2027-01-duplicates-extra-001.json` adds 704 later duplicate snapshots from the latest main snapshot. The archive rows cover 64 fixture groups; three additional fixtures have one canonical registration each: Genoa–Monza, Venezia–Roma and AC Milan–Fiorentina on 5 January 2027. Every archived row links to its canonical fixture ID and hash.

The reconciliation was limited to groups where every row was still pending and stake was exactly zero; settled or staked duplicate groups are refused for manual review. The archive is retained for audit and is not included in public ledger counts, calibration, or settlement. Do not copy quarantined rows back into the monthly ledger. Git history also preserves the pre-reconciliation source file.

Quarantine shards are append-only. The validator checks each shard against the current canonical ledger and rejects duplicate hashes across shards.
