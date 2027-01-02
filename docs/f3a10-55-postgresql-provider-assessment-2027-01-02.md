# F3a.10.55 — PostgreSQL provider assessment for WolfEdge

Date: 2027-01-02
Branch: `nba-canonical-game-identity`

## Decision

Keep PostgreSQL as WolfEdge's only system-of-record database. Use **Neon Free as the preferred zero-cost development / staging / read-only shadow-evaluation target**, subject to an actual connection and workload test. Do not migrate production or change the configured database endpoint as part of this decision.

This is a provider selection for a free non-production environment, not a claim that a free tier is production-grade.

## Why PostgreSQL remains the correct engine

WolfEdge's persisted contracts depend on relational transactions, foreign keys, typed canonical targets, uniqueness and check constraints, append-only event history, bitemporal lookups, and SQLAlchemy/Alembic migrations. PostgreSQL supports the existing implementation without a data-model rewrite. SQLite remains useful for fast isolated tests, not as the shared historical database.

The repository already uses `DATABASE_URL`, SQLAlchemy, Psycopg 3 and Alembic. `backend/.env.example` contains a Neon-style PostgreSQL URL. The NBA shadow CLI explicitly requires PostgreSQL and runs inside `SET TRANSACTION READ ONLY` followed by unconditional rollback.

## Free-tier comparison (official plan documentation checked 2027-01-02)

| Provider | Free PostgreSQL allowance | Operational caveats | Fit for WolfEdge |
|---|---|---|---|
| **Neon Free** | 1 GB per project (up to 20 GB across projects), 100 CU-hours/project/month, up to 2 CU, 5 GB public egress/project/month, 10 branches/project | Compute sleeps after 5 minutes idle; 6-hour instant-restore window (up to 1 GB changes), one manual snapshot, community support; storage is a hard per-project limit | Best match for disposable/staging branches and bounded read-only shadow tests. Branching is useful for migration rehearsal. Not sufficient evidence of production durability. |
| **Supabase Free** | 500 MB database, shared compute with 500 MB RAM, up to 2 active free projects | Pauses after 7 days of low activity; no automatic backups on Free (manual backups only) | Viable alternative if Supabase Auth/Storage/Realtime is needed, but those services are not a reason to change WolfEdge's current database architecture. Smaller database allowance and inactivity pause are disadvantages for this workload. |
| **Railway Free** | $5 monthly resource usage credit; single-node Postgres supported; one 0.5 GB volume, up to 1 vCPU / 0.5 GB RAM per service | Resource-credit model; services sleep when idle; only 0.5 GB volume | Useful for a compact demo or app stack, but the smaller volume and metered resource budget make it less suitable for historical observation retention. |

Official references:
- Neon plans: https://neon.com/docs/introduction/plans
- Supabase database-only pricing and limits: https://supabase.com/kb/faqs/platform/database-only-cost
- Supabase Free backups: https://supabase.com/kb/faqs/platform/free-plan-backups
- Supabase pausing: https://supabase.com/docs/guides/platform/free-project-pausing
- Railway Free plan: https://docs.railway.com/pricing/free-plan

Plan limits can change; re-check provider documentation before provisioning or relying on a quota.

## WolfEdge-specific assessment

1. **Historical retention is the primary free-tier constraint.** Neon’s 1 GB per project is twice Supabase Free's 500 MB, but the observation ledger, indexes, identity events, predictions, and audit records can eventually exceed either allowance. No provider's free tier should be treated as unlimited historical storage.
2. **Idle suspension is acceptable for development, not for time-sensitive serving.** Neon Free sleeps after five minutes idle; cold-start latency and availability are incompatible with assuming always-on prediction/API service.
3. **Backups are a separate requirement.** Neon Free's short restore history and one manual snapshot are not a substitute for independent, tested `pg_dump` backups. Supabase Free has no automatic backups.
4. **Branching helps migration safety.** Neon branches can be used to rehearse Alembic upgrades and test schema changes without touching the source database. Keep production data out of ephemeral branches unless the data handling policy permits it.
5. **No vendor-specific runtime dependency is required.** Keep standard PostgreSQL URLs, Psycopg, SQLAlchemy and Alembic. Avoid Neon-only SQL or extensions in the core schema unless separately justified.
6. **Do not run historical evaluation against a writable endpoint.** Keep the existing CLI's read-only transaction and rollback guarantees. Use a least-privilege read-only database role as an additional control when credentials are provisioned.

## Acceptance gate before using Neon for real-history shadow evaluation

- A Neon project is explicitly connected and the endpoint is supplied through the existing secret/environment configuration; never commit credentials or paste them into source files.
- Confirm PostgreSQL version, UTC/timezone behavior, SSL, connection limits and SQLAlchemy connectivity.
- Apply migrations only to an empty disposable branch first; inspect the diff and test upgrade behavior before any real dataset is attached.
- Load or connect to a representative, authorized historical dataset without bulk backfill unless separately approved.
- Run `run_nba_efficiency_shadow.py --list-providers` and record actual provider coverage.
- Run the historical shadow CLI under its read-only transaction; capture exact provider/game coverage, unresolved/conflicting identity counts, comparable populations and metric deltas.
- Independently verify backups and a restore drill before any database is considered authoritative.
- Do not wire the canonical readers into the live NBA model until the shadow evidence passes review.

## Explicit non-actions

No provider project was provisioned or connected by this change. No credentials were accessed. No database endpoint, schema, production configuration, migration execution, backfill, provider API, model, calibration, stake, deployment, or Cloudflare setting was changed. PR #29 and PR #30 remain unmerged.

## Outcome

**Recommended:** Neon Free for WolfEdge development/staging and bounded historical shadow evaluation after connection and acceptance checks. Keep PostgreSQL portable and keep production database selection separate from the free-tier experiment. If the dataset exceeds 1 GB or the workload needs always-on service, automated backups, stronger recovery, or an availability commitment, move to a paid PostgreSQL tier or another managed PostgreSQL service rather than splitting the system across different database engines.
