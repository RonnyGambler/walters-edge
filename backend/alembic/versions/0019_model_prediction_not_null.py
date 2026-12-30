"""Require non-null core ModelPrediction fields on partially provisioned databases.

Revision ID: 0019
Revises: 0018
"""
import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

TABLE = "model_predictions"
REQUIRED = (
    "match_id",
    "match_date",
    "market",
    "side",
    "calibrated",
    "stake",
    "outlier",
    "flags",
    "updated_at",
)


def upgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return

    columns = {
        item["name"]: item
        for item in sa.inspect(bind).get_columns(TABLE)
    }
    missing = sorted(set(REQUIRED) - set(columns))
    if missing:
        raise RuntimeError(
            "cannot enforce ModelPrediction NOT NULL invariants: "
            f"model_predictions is missing columns {missing}"
        )

    nullable = [name for name in REQUIRED if columns[name]["nullable"]]
    if not nullable:
        return

    expressions = ", ".join(
        f"SUM(CASE WHEN {name} IS NULL THEN 1 ELSE 0 END) AS {name}"
        for name in nullable
    )
    counts = bind.execute(
        sa.text(f"SELECT {expressions} FROM {TABLE}")
    ).mappings().one()
    invalid = {name: counts[name] for name in nullable if counts[name]}
    if invalid:
        raise RuntimeError(
            "cannot enforce ModelPrediction NOT NULL invariants: "
            f"existing NULL values require manual review: {invalid}"
        )

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            for name in nullable:
                batch.alter_column(
                    name,
                    existing_type=columns[name]["type"],
                    nullable=False,
                )
    else:
        for name in nullable:
            op.alter_column(
                TABLE,
                name,
                existing_type=columns[name]["type"],
                nullable=False,
            )


def downgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return

    columns = {
        item["name"]: item
        for item in sa.inspect(bind).get_columns(TABLE)
    }
    present = [name for name in reversed(REQUIRED) if name in columns and not columns[name]["nullable"]]
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            for name in present:
                batch.alter_column(
                    name,
                    existing_type=columns[name]["type"],
                    nullable=True,
                )
    else:
        for name in present:
            op.alter_column(
                TABLE,
                name,
                existing_type=columns[name]["type"],
                nullable=True,
            )
