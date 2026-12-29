"""Migration tests for database-enforced ModelPrediction safety."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext


MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic" / "versions" / "0018_model_prediction_integrity.py"
)
SPEC = importlib.util.spec_from_file_location("migration_0018", MIGRATION_PATH)
MIGRATION = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MIGRATION)


def run_upgrade(connection):
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        MIGRATION.upgrade()


def prediction_table(engine):
    with engine.begin() as connection:
        connection.execute(sa.text(
            "CREATE TABLE model_predictions ("
            "id INTEGER PRIMARY KEY, stake FLOAT NOT NULL, side VARCHAR(8) NOT NULL, "
            "p_raw FLOAT, p_cal FLOAT, p_implied_novig FLOAT, odds FLOAT, "
            "edge_pct FLOAT, result VARCHAR(6), calibrated BOOLEAN NOT NULL, "
            "outlier BOOLEAN NOT NULL)"
        ))


def test_migration_adds_prediction_constraints_and_database_rejects_invalid_stakes():
    engine = sa.create_engine("sqlite:///:memory:")
    prediction_table(engine)
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO model_predictions "
            "(id,stake,side,calibrated,outlier) VALUES (1,0,'none',0,0)"
        ))
        run_upgrade(connection)
        constraints = {
            item["name"]
            for item in sa.inspect(connection).get_check_constraints("model_predictions")
        }
        assert "ck_model_predictions_stake_bounds" in constraints
        assert "ck_model_predictions_staked_record" in constraints
        connection.execute(sa.text(
            "INSERT INTO model_predictions "
            "(id,stake,side,p_raw,p_cal,p_implied_novig,odds,edge_pct,calibrated,outlier) "
            "VALUES (3,0.5,'home',0.58,0.6,0.5,1.9,8,1,0)"
        ))

    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as connection:
            connection.execute(sa.text(
                "INSERT INTO model_predictions "
                "(id,stake,side,calibrated,outlier) VALUES (2,-0.5,'none',0,0)"
            ))
    engine.dispose()


def test_migration_refuses_legacy_staked_rows_without_calibration():
    engine = sa.create_engine("sqlite:///:memory:")
    prediction_table(engine)
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO model_predictions "
            "(id,stake,side,p_cal,odds,edge_pct,calibrated,outlier) "
            "VALUES (1,1,'home',0.6,1.9,8,0,0)"
        ))
    with pytest.raises(RuntimeError, match="invalid rows"):
        with engine.begin() as connection:
            run_upgrade(connection)
    with engine.connect() as connection:
        constraints = sa.inspect(connection).get_check_constraints("model_predictions")
    assert constraints == []
    engine.dispose()
