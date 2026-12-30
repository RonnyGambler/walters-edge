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
DOWNGRADE_STATE = "_alembic_0019_model_prediction_nullable"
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

    # Persist exactly which columns this revision changes. A pre-existing
    # ORM-created table may already have some/all columns NOT NULL; downgrade
    # must not relax constraints that this migration did not add.
    op.create_table(
        DOWNGRADE_STATE,
        sa.Column("column_name", sa.String(length=64), primary_key=True),
    )
    bind.execute(
        sa.text(
            f"INSERT INTO {DOWNGRADE_STATE} (column_name) "
            "VALUES (:column_name)"
        ),
        [{"column_name": name} for name in nullable],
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
    tables = set(sa.inspect(bind).get_table_names())
    if TABLE not in tables or DOWNGRADE_STATE not in tables:
        return

    columns = {
        item["name"]: item
        for item in sa.inspect(bind).get_columns(TABLE)
    }
    changed = [
        row[0]
        for row in bind.execute(
            sa.text(f"SELECT column_name FROM {DOWNGRADE_STATE}")
        )
        if row[0] in columns and not columns[row[0]]["nullable"]
    ]

    if bind.dialect.name == "sqlite":
        if changed:
            with op.batch_alter_table(TABLE) as batch:
                for name in changed:
                    batch.alter_column(
                        name,
                        existing_type=columns[name]["type"],
                        nullable=True,
                    )
    else:
        for name in changed:
            op.alter_column(
                TABLE,
                name,
                existing_type=columns[name]["type"],
                nullable=True,
            )

    op.drop_table(DOWNGRADE_STATE)
