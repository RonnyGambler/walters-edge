"""Enforce safe ModelPrediction probabilities and stake invariants.

Revision ID: 0018
Revises: 0017
"""
import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

TABLE = "model_predictions"
CONSTRAINTS = {
    "ck_model_predictions_stake_bounds": "stake >= 0 AND stake <= 3",
    "ck_model_predictions_side": "side IN ('home', 'away', 'none', 'over', 'under', 'yes', 'no')",
    "ck_model_predictions_p_raw": "p_raw IS NULL OR (p_raw >= 0 AND p_raw <= 1)",
    "ck_model_predictions_p_cal": "p_cal IS NULL OR (p_cal >= 0 AND p_cal <= 1)",
    "ck_model_predictions_p_implied": "p_implied_novig IS NULL OR (p_implied_novig >= 0 AND p_implied_novig <= 1)",
    "ck_model_predictions_odds": "odds IS NULL OR (odds > 1 AND odds < 1e308)",
    "ck_model_predictions_edge": "edge_pct IS NULL OR (edge_pct >= -100 AND edge_pct <= 100)",
    "ck_model_predictions_result": "result IS NULL OR result IN ('win', 'loss', 'push')",
    "ck_model_predictions_staked_record": (
        "stake = 0 OR (calibrated = TRUE AND side <> 'none' AND odds > 1 "
        "AND odds IS NOT NULL AND p_cal IS NOT NULL AND edge_pct IS NOT NULL "
        "AND edge_pct >= 5.5 AND edge_pct < 13 AND outlier = FALSE)"
    ),
}


def upgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return
    columns = {item["name"] for item in sa.inspect(bind).get_columns(TABLE)}
    required = {
        "stake", "side", "p_raw", "p_cal", "p_implied_novig",
        "odds", "edge_pct", "result", "calibrated", "outlier",
    }
    if not required.issubset(columns):
        missing = sorted(required - columns)
        raise RuntimeError(
            "cannot enforce ModelPrediction integrity constraints: "
            f"model_predictions is missing columns {missing}"
        )

    invalid = bind.execute(sa.text(
        "SELECT COUNT(*) FROM model_predictions WHERE "
        "stake < 0 OR stake > 3 "
        "OR side NOT IN ('home', 'away', 'none', 'over', 'under', 'yes', 'no') "
        "OR (p_raw IS NOT NULL AND (p_raw < 0 OR p_raw > 1)) "
        "OR (p_cal IS NOT NULL AND (p_cal < 0 OR p_cal > 1)) "
        "OR (p_implied_novig IS NOT NULL AND (p_implied_novig < 0 OR p_implied_novig > 1)) "
        "OR (odds IS NOT NULL AND (odds <= 1 OR odds >= 1e308)) "
        "OR (edge_pct IS NOT NULL AND (edge_pct < -100 OR edge_pct > 100)) "
        "OR (result IS NOT NULL AND result NOT IN ('win', 'loss', 'push')) "
        "OR (stake > 0 AND (calibrated = FALSE OR side = 'none' OR odds IS NULL "
        "OR odds <= 1 OR p_cal IS NULL OR edge_pct IS NULL OR edge_pct < 5.5 "
        "OR edge_pct >= 13 OR outlier = TRUE))"
    )).scalar_one()
    if invalid:
        raise RuntimeError(
            f"cannot enforce ModelPrediction integrity constraints: {invalid} invalid rows; "
            "review legacy predictions before retrying migration 0018"
        )

    existing = {item["name"] for item in sa.inspect(bind).get_check_constraints(TABLE)}
    missing = [(name, condition) for name, condition in CONSTRAINTS.items() if name not in existing]
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            for name, condition in missing:
                batch.create_check_constraint(name, condition)
    else:
        for name, condition in missing:
            op.create_check_constraint(name, TABLE, condition)


def downgrade():
    bind = op.get_bind()
    if TABLE not in sa.inspect(bind).get_table_names():
        return
    existing = {item["name"] for item in sa.inspect(bind).get_check_constraints(TABLE)}
    present = [name for name in reversed(list(CONSTRAINTS)) if name in existing]
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table(TABLE) as batch:
            for name in present:
                batch.drop_constraint(name, type_="check")
    else:
        for name in present:
            op.drop_constraint(name, TABLE, type_="check")
