"""Persist append-only, bitemporal provider identity claims for teams and games.

Revision ID: 0022
Revises: 0021
"""
import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

TABLE = "provider_identity_claim_events"
TRIGGER_FUNCTION = "wolfedge_reject_provider_identity_mutation"


def _create_append_only_triggers(bind):
    if bind.dialect.name == "postgresql":
        op.execute(
            f"CREATE FUNCTION {TRIGGER_FUNCTION}() "
            "RETURNS trigger LANGUAGE plpgsql AS "
            "'BEGIN RAISE EXCEPTION ''provider identity claims are append-only''; END;'"
        )
        op.execute(
            f"CREATE TRIGGER trg_{TABLE}_append_only "
            f"BEFORE UPDATE OR DELETE ON {TABLE} "
            f"FOR EACH ROW EXECUTE FUNCTION {TRIGGER_FUNCTION}()"
        )
    elif bind.dialect.name == "sqlite":
        for operation in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER trg_{TABLE}_no_{operation.lower()} "
                f"BEFORE {operation} ON {TABLE} "
                "BEGIN SELECT RAISE(ABORT, 'provider identity claims are append-only'); END"
            )
    else:
        raise RuntimeError(
            f"append-only provider identity claims are unsupported on {bind.dialect.name}"
        )


def upgrade():
    bind = op.get_bind()
    if TABLE in set(sa.inspect(bind).get_table_names()):
        raise RuntimeError(
            f"{TABLE} already exists outside revision 0022; reconcile schema before migration"
        )

    op.create_table(
        TABLE,
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("sport", sa.String(4), nullable=False),
        sa.Column("entity_type", sa.String(12), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("external_id", sa.String(120), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("canonical_team_id", sa.Integer(), sa.ForeignKey("teams.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("canonical_match_id", sa.Integer(), sa.ForeignKey("matches.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("evidence_ref", sa.String(200), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("reviewer", sa.String(80), nullable=True),
        sa.Column("supersedes_event_id", sa.String(36), nullable=True),
        sa.UniqueConstraint(
            "event_id", "sport", "entity_type", "provider", "external_id",
            name="uq_provider_identity_event_key",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_event_id", "sport", "entity_type", "provider", "external_id"],
            [f"{TABLE}.event_id", f"{TABLE}.sport", f"{TABLE}.entity_type",
             f"{TABLE}.provider", f"{TABLE}.external_id"],
            name="fk_provider_identity_supersedes_same_key",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("entity_type IN ('team', 'game')", name="ck_provider_identity_entity_type"),
        sa.CheckConstraint(
            "status IN ('verified', 'unresolved', 'conflict', 'revoked')",
            name="ck_provider_identity_status",
        ),
        sa.CheckConstraint(
            "length(trim(sport)) > 0 AND length(trim(provider)) > 0 "
            "AND length(trim(external_id)) > 0 AND length(trim(evidence_ref)) > 0 "
            "AND length(trim(source)) > 0",
            name="ck_provider_identity_required_text",
        ),
        sa.CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name="ck_provider_identity_valid_interval",
        ),
        sa.CheckConstraint(
            "(status = 'verified' AND entity_type = 'team' "
            "AND canonical_team_id IS NOT NULL AND canonical_match_id IS NULL) OR "
            "(status = 'verified' AND entity_type = 'game' "
            "AND canonical_team_id IS NULL AND canonical_match_id IS NOT NULL) OR "
            "(status IN ('unresolved', 'conflict', 'revoked') "
            "AND canonical_team_id IS NULL AND canonical_match_id IS NULL)",
            name="ck_provider_identity_typed_target",
        ),
    )
    op.create_index(
        "ix_provider_identity_exact_key_time", TABLE,
        ["sport", "entity_type", "provider", "external_id", "recorded_at"],
    )
    _create_append_only_triggers(bind)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(f"DROP TRIGGER IF EXISTS trg_{TABLE}_append_only ON {TABLE}")
        op.execute(f"DROP FUNCTION IF EXISTS {TRIGGER_FUNCTION}()")
    elif bind.dialect.name == "sqlite":
        for operation in ("update", "delete"):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{TABLE}_no_{operation}")
    op.drop_table(TABLE)
