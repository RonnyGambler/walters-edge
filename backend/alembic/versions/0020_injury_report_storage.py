"""Create append-only injury fetch and observation storage.

Revision ID: 0020
Revises: 0019
"""
import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    existing = {"injury_report_fetches", "injury_report_observations"} & tables
    if existing:
        raise RuntimeError(
            "injury persistence tables already exist outside revision 0020: "
            f"{sorted(existing)}; reconcile schema before migration"
        )

    op.create_table(
        "injury_report_fetches",
        sa.Column("fetch_id", sa.String(length=80), primary_key=True),
        sa.Column("sport", sa.String(length=4), nullable=False),
        sa.Column("league", sa.String(length=24), nullable=False),
        sa.Column("provider_league_id", sa.String(length=32), nullable=False),
        sa.Column("season", sa.Integer(), nullable=False),
        sa.Column("query_date", sa.String(length=10), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("coverage_status", sa.String(length=24), nullable=False),
        sa.Column("coverage_evidence_ref", sa.String(length=200), nullable=True),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("result_count", sa.Integer(), nullable=True),
        sa.Column("normalizer_version", sa.String(length=40), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "coverage_status IN ('complete', 'partial', 'empty_unknown', 'not_covered', 'provider_error')",
            name="ck_injury_report_fetch_coverage",
        ),
        sa.CheckConstraint(
            "result_count IS NULL OR result_count >= 0",
            name="ck_injury_report_fetch_result_count",
        ),
        sa.CheckConstraint(
            "((coverage_status IN ('provider_error', 'not_covered') AND result_count IS NULL) "
            "OR (coverage_status = 'complete' AND result_count IS NOT NULL AND result_count >= 0) "
            "OR (coverage_status = 'partial' AND result_count IS NOT NULL AND result_count > 0) "
            "OR (coverage_status = 'empty_unknown' AND result_count IS NOT NULL AND result_count = 0))",
            name="ck_injury_report_fetch_coverage_count",
        ),
        sa.CheckConstraint(
            "(coverage_status = 'provider_error' AND error_code IS NOT NULL) "
            "OR (coverage_status <> 'provider_error' AND error_code IS NULL)",
            name="ck_injury_report_fetch_error_code",
        ),
        sa.CheckConstraint(
            "coverage_status <> 'complete' OR coverage_evidence_ref IS NOT NULL",
            name="ck_injury_report_fetch_complete_evidence",
        ),
    )
    op.create_index(
        "ix_injury_report_fetches_observed_at",
        "injury_report_fetches", ["observed_at"],
    )
    op.create_index(
        "ix_injury_report_fetch_scope",
        "injury_report_fetches", ["sport", "league", "query_date"],
    )

    op.create_table(
        "injury_report_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "fetch_id", sa.String(length=80),
            sa.ForeignKey("injury_report_fetches.fetch_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider_player_id", sa.String(length=32), nullable=False),
        sa.Column("provider_team_id", sa.String(length=32), nullable=False),
        sa.Column("provider_fixture_id", sa.String(length=32), nullable=True),
        sa.Column("status_raw", sa.String(length=80), nullable=True),
        sa.Column("reason_raw", sa.String(length=120), nullable=True),
        sa.Column("status_normalized", sa.String(length=24), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint(
            "status_normalized IN ('out', 'questionable', 'doubtful', 'probable', 'unknown')",
            name="ck_injury_report_observation_status",
        ),
    )
    op.create_index(
        "uq_injury_report_observation_fixture_known",
        "injury_report_observations",
        ["fetch_id", "provider_player_id", "provider_team_id", "provider_fixture_id"],
        unique=True,
        postgresql_where=sa.text("provider_fixture_id IS NOT NULL"),
        sqlite_where=sa.text("provider_fixture_id IS NOT NULL"),
    )
    op.create_index(
        "uq_injury_report_observation_fixture_null",
        "injury_report_observations",
        ["fetch_id", "provider_player_id", "provider_team_id"],
        unique=True,
        postgresql_where=sa.text("provider_fixture_id IS NULL"),
        sqlite_where=sa.text("provider_fixture_id IS NULL"),
    )
    op.create_index(
        "ix_injury_report_observation_player",
        "injury_report_observations", ["provider_player_id"],
    )
    op.create_index(
        "ix_injury_report_observation_team",
        "injury_report_observations", ["provider_team_id"],
    )

    # Enforce append-only semantics even for direct SQL writers.
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE FUNCTION wolfedge_reject_injury_history_mutation() "
            "RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN RAISE EXCEPTION ''injury history is append-only''; END;'"
        )
        for table in ("injury_report_fetches", "injury_report_observations"):
            op.execute(
                f"CREATE TRIGGER trg_{table}_append_only "
                f"BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION wolfedge_reject_injury_history_mutation()"
            )
    elif bind.dialect.name == "sqlite":
        for table in ("injury_report_fetches", "injury_report_observations"):
            for operation in ("UPDATE", "DELETE"):
                op.execute(
                    f"CREATE TRIGGER trg_{table}_no_{operation.lower()} "
                    f"BEFORE {operation} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'injury history is append-only'); END"
                )
    else:
        raise RuntimeError(
            f"append-only injury storage is unsupported on {bind.dialect.name}"
        )


def downgrade():
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if bind.dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS trg_injury_report_observations_append_only ON injury_report_observations")
        op.execute("DROP TRIGGER IF EXISTS trg_injury_report_fetches_append_only ON injury_report_fetches")
        op.execute("DROP FUNCTION IF EXISTS wolfedge_reject_injury_history_mutation()")
    elif bind.dialect.name == "sqlite":
        for table in ("injury_report_observations", "injury_report_fetches"):
            for operation in ("update", "delete"):
                op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_no_{operation}")
    if "injury_report_observations" in tables:
        op.drop_table("injury_report_observations")
    if "injury_report_fetches" in tables:
        op.drop_table("injury_report_fetches")
