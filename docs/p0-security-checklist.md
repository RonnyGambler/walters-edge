# P0 — Security and data integrity checklist

## Implemented on staging

- [x] WebSocket access uses short-lived, single-use tickets with Origin and account-state checks; no JWT fallback in the socket URL.
- [x] Refresh rotation, logout, and account suspension serialize on the user row; refresh reuse revokes the token family.
- [x] Admin privilege reductions lock the active-admin set and preserve the last active administrator.
- [x] Login rate limiting uses the peer address unless the direct peer belongs to an explicitly configured trusted proxy; forwarded headers are not trusted by default.
- [x] PostgreSQL task/sync locks are atomic and fail closed; historical sync state is row-locked and concurrency-tested.
- [x] Ledger files use atomic replacement; monthly entries validate immutable hashes, unique IDs, dates, numeric ranges, and paper stake=0.
- [x] The ledger preloads every month represented in the slate before indexing fixture IDs. CI validates all monthly files and the quarantine archive.
- [x] The 2027-01 duplicate-registration incident was reconciled: 64 canonical entries remain in the January monthly ledger; 2,599 later pending, zero-stake duplicates are preserved unchanged in docs/data/ledger_quarantine/2027-01-duplicates.json.
- [x] Live and historical soccer ingestion share provider-scoped af-<fixture_id> identity and strict team/fixture validation (migration 0017).
- [x] Prediction persistence validates probabilities, odds, edge, calibration, completeness, outlier state, and the configured edge-to-units schedule before writes.
- [x] Database constraints enforce ModelPrediction probability, odds, side/result, and positive-stake invariants (migration 0018). Migration preflight refuses to rewrite invalid legacy rows.
- [x] Each fixture pipeline run is isolated in a database savepoint; one fixture failure cannot commit its partial writes.
- [x] Push and pull-request CI runs migrations, PostgreSQL concurrency tests, ledger validation, Python tests, and Node atomic-write tests.

## Deployment gates — deliberately not executed

- [ ] Configure TRUSTED_PROXY_IPS with the exact reverse-proxy peer CIDRs used by the production deployment. Leaving it empty is safe but may rate-limit users behind a shared proxy as one address.
- [ ] Run and review migration 0017/0018 against the target database. Migration 0018 intentionally aborts if legacy prediction rows violate the new invariants; inspect those rows rather than bypassing the preflight.
- [ ] Verify production secrets, provider credentials, API request budget, and licensing before any historical data acquisition.
- [ ] Keep experimental models in shadow mode. Do not activate calibration or connect experimental engines to stakes without sufficient versioned out-of-sample evidence and a separate manual approval.
- [ ] Merge PR #6 and deploy only after explicit owner approval.

No live provider backfill, paid API call, calibration activation, merge, or deployment is part of this staging completion.
