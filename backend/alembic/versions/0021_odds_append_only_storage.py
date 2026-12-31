"""Create immutable append-only bookmaker odds snapshots and observations.

Revision ID: 0021
Revises: 0020
"""
import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None

SNAPSHOTS = "odds_market_snapshots"
OBSERVATIONS = "odds_observations"
TRIGGER_FUNCTION = "wolfedge_reject_odds_history_mutation"


def _create_append_only_triggers(bind):
    if bind.dialect.name == "postgresql":
        op.execute(
            f"CREATE FUNCTION {TRIGGER_FUNCTION}() "
            "RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN RAISE EXCEPTION ''odds history is append-only''; END;'"
        )
        for table in (SNAPSHOTS, OBSERVATIONS):
            op.execute(
                f"CREATE TRIGGER trg_{table}_append_only "
                f"BEFORE UPDATE OR DELETE ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {TRIGGER_FUNCTION}()"
            )
    elif bind.dialect.name == "sqlite":
        for table in (SNAPSHOTS, OBSERVATIONS):
            for operation in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER trg_{table}_no_{operation.lower()} "
                    f"BEFORE {operation} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'odds history is append-only'); END"
                )
    else:
        raise RuntimeError(
            f"append-only odds storage is unsupported on {bind.dialect.name}"
        )


def upgrade():
    bind = op.get_bind()
    existing = {SNAPSHOTS, OBSERVATIONS} & set(sa.inspect(bind).get_table_names())
    if existing:
        raise RuntimeError(
            "odds persistence tables already exist outside revision 0021: "
            f"{sorted(existing)}; reconcile schema before migration"
        )

    op.create_table(
        SNAPSHOTS,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("provider_event_id", sa.String(length=80), nullable=False),
        sa.Column("bookmaker_key", sa.String(length=80), nullable=False),
        sa.Column("bookmaker_title", sa.String(length=120), nullable=True),
        sa.Column("market_key", sa.String(length=40), nullable=False),
        sa.Column("period", sa.String(length=40), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_payload_hash", sa.String(length=64), nullable=False),
        sa.Column("normalizer_version", sa.String(length=40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "provider", "provider_event_id", "bookmaker_key", "market_key",
            "period", "observed_at", "raw_payload_hash", "normalizer_version",
            name="uq_odds_market_snapshot_identity",
        ),
        sa.CheckConstraint("length(trim(provider)) > 0", name="ck_odds_snapshot_provider_nonempty"),
        sa.CheckConstraint("length(trim(provider_event_id)) > 0", name="ck_odds_snapshot_event_nonempty"),
        sa.CheckConstraint("length(trim(bookmaker_key)) > 0", name="ck_odds_snapshot_bookmaker_nonempty"),
        sa.CheckConstraint("length(trim(market_key)) > 0", name="ck_odds_snapshot_market_nonempty"),
        sa.CheckConstraint("length(raw_payload_hash) = 64", name="ck_odds_snapshot_hash_length"),
    )
    op.create_index(
        "ix_odds_snapshot_event_market_time", SNAPSHOTS,
        ["provider_event_id", "market_key", "observed_at"],
    )
    op.create_index(
        "ix_odds_snapshot_book_market_time", SNAPSHOTS,
        ["bookmaker_key", "market_key", "observed_at"],
    )

    op.create_table(
        OBSERVATIONS,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "snapshot_id", sa.Integer(),
            sa.ForeignKey(f"{SNAPSHOTS}.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("outcome_key", sa.String(length=40), nullable=False),
        sa.Column("outcome_name", sa.String(length=120), nullable=False),
        sa.Column("line", sa.Numeric(12, 4), nullable=True),
        sa.Column("line_key", sa.String(length=80), nullable=False),
        sa.Column("odds_decimal", sa.Numeric(12, 6), nullable=False),
        sa.Column("observation_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "snapshot_id", "observation_fingerprint",
            name="uq_odds_observation_fingerprint",
        ),
        sa.UniqueConstraint(
            "snapshot_id", "outcome_key", "line_key",
            name="uq_odds_observation_outcome_line",
        ),
        sa.CheckConstraint("odds_decimal > 1", name="ck_odds_observation_decimal_gt_one"),
        sa.CheckConstraint("length(trim(outcome_key)) > 0", name="ck_odds_observation_outcome_nonempty"),
        sa.CheckConstraint("length(trim(line_key)) > 0", name="ck_odds_observation_line_key_nonempty"),
        sa.CheckConstraint("length(observation_fingerprint) = 64", name="ck_odds_observation_fingerprint_length"),
    )
    op.create_index("ix_odds_observations_snapshot", OBSERVATIONS, ["snapshot_id"])

    _create_append_only_triggers(bind)


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if bind.dialect.name == "postgresql":
        for table in (OBSERVATIONS, SNAPSHOTS):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_append_only ON {table}")
        op.execute(f"DROP FUNCTION IF EXISTS {TRIGGER_FUNCTION}()")
    elif bind.dialect.name == "sqlite":
        for table in (OBSERVATIONS, SNAPSHOTS):
            for operation in ("update", "delete"):
                op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_{operation}")
    if OBSERVATIONS in tables:
        op.drop_table(OBSERVATIONS)
    if SNAPSHOTS in tables:
        op.drop_table(SNAPSHOTS)
