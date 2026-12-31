# Result Evidence Contract Implementation Plan

> **For agentic workers:** Execute task-by-task with test-driven development and verify the full suite before claiming completion.

**Goal:** Add a pure, immutable, read-only SOC/NBA result-evidence contract that selects observations strictly as-of a knowledge cutoff and fails closed on missing, non-final, ambiguous or conflicting evidence.

**Architecture:** A standalone engine module accepts already-normalized observations and an already-approved canonical fixture ID. It performs no database reads, provider calls, writes, policy precedence or market settlement. It selects the latest captured version per complete provider/feed/entity namespace before applying finality, then returns resolved/unresolved/conflict with explicit lineage.

**Tech Stack:** Python 3, dataclasses, datetime, pytest; no new dependencies.

**Spec:** `docs/p1-soccer-nba-result-policy-decision-matrix.md` and `docs/p1-soccer-nba-result-evidence-lifecycle-proposal.md`.

## Global Constraints

- Active sports are SOC and NBA only.
- No provider calls, real-data backfills, paid API calls, database migration or DB reader/writer.
- No inference of canonical fixture identity; caller must supply an approved canonical fixture ID.
- `captured_at` is the system knowledge clock; include only values strictly earlier than `known_at`.
- Select latest version per namespace before filtering status, so a later non-final correction cannot resurrect an older final row.
- No provider precedence; disagreements fail closed as conflict.
- Preserve `provider_published_at` separately; never infer it from capture.
- Keep `main`, merge, deploy and live stakes untouched.

## Review Focus

- Naive or invalid timestamps → reject at the public contract boundary.
- Duplicate namespace/version with different payload hashes → conflict, never overwrite.
- Latest correction changes final to non-final → unresolved, never fall back to older final.
- Multiple providers/feed namespaces disagree → conflict, no silent precedence.
- Empty or absent fixture crosswalk → unresolved, no fuzzy matching.

---

### Task 1: Add failing contract tests

**Files:**
- Create: `backend/tests/test_result_evidence_contract.py`

**Interfaces:**
- Consumes: proposed `ResultObservation` and `resolve_result_observations`.
- Produces: exact behavior for immutable observations, strict cutoff, namespace versioning, finality, agreement/conflict and abstention.

- [ ] Test one final observation before cutoff resolves.
- [ ] Test observation exactly at cutoff is excluded.
- [ ] Test naive `known_at` and `captured_at` are rejected.
- [ ] Test latest version per provider/product/entity is selected before status filtering.
- [ ] Test later non-final correction makes resolution unresolved instead of reviving older final.
- [ ] Test cross-provider agreement resolves with both observations retained.
- [ ] Test cross-provider disagreement returns conflict.
- [ ] Test same namespace/version timestamp with different payload hashes returns conflict.
- [ ] Test missing canonical fixture mapping returns unresolved.
- [ ] Test source publication time remains distinct from capture time.
- [ ] Run the focused test and verify it fails because the module/API is absent.

### Task 2: Implement the pure contract

**Files:**
- Create: `backend/app/engine/result_evidence.py`
- Test: `backend/tests/test_result_evidence_contract.py`

**Interfaces:**
- `ResultObservation`: frozen dataclass with complete provider namespace, optional canonical fixture ID, aware captured/published/effective timestamps, normalized status, immutable normalized result pairs, payload hash and normalizer version.
- `ResultResolution`: frozen dataclass with `status` in resolved/unresolved/conflict, selected observations, normalized result and reason.
- `resolve_result_observations(observations, *, expected_sport, canonical_fixture_id, known_at)`: pure function; no side effects.

- [ ] Validate all non-empty namespace and version/hash fields.
- [ ] Validate aware timestamps and normalized-result key uniqueness.
- [ ] Filter by expected sport and exact canonical fixture identity; missing identity returns unresolved.
- [ ] Exclude captured_at >= known_at.
- [ ] Deduplicate exact retries; same namespace/time with different hash conflicts.
- [ ] Select latest captured version for each provider/product/sport/entity-kind/external-ID namespace.
- [ ] Only after latest-version selection, require final status.
- [ ] Compare normalized result across all selected namespaces; agreement resolves, disagreement conflicts.
- [ ] Preserve all selected observations as resolution lineage; do not choose a preferred provider.
- [ ] Run focused and full test suites.

### Task 3: Review and verify

**Files:**
- Review: new module and test file.
- Update: `docs/p1-soccer-nba-result-policy-decision-matrix.md` and `docs/p0-security-checklist.md` only after test verification.

- [ ] Verify exact branch HEAD and diff.
- [ ] Run complete backend test suite and PostgreSQL workflow.
- [ ] Inspect workflow logs and confirm exact SHA.
- [ ] Mark only the pure contract as implemented; do not mark persistence, reader, settlement lifecycle or OOS labels complete.
- [ ] Keep PR #6 draft/open/unmerged and no deployment.

