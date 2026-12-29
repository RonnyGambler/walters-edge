# Ledger quarantine

The 2027-01 monthly ledger previously contained repeated registrations of the same future fixtures. The cause was that the scheduled ledger process loaded the current and previous months but did not preload future months present in the slate.

The primary ledger now keeps the earliest registration for each fixture. All 2,663 later duplicate rows were copied unchanged to 2027-01-duplicates.json (the original 2,599 plus 64 additional duplicates found in the latest main snapshot), covering 64 fixture groups, with each archived row linked to its canonical ID and hash. The reconciliation was limited to groups where every row was still pending and stake was exactly zero; settled or staked groups are refused by the reconciliation script for manual review.

The archive is retained for audit and is not included in public ledger counts, calibration, or settlement. Do not copy quarantined rows back into the monthly ledger. Git history also preserves the pre-reconciliation source file.
