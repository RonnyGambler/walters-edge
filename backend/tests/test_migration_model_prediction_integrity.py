"""Migration tests for database-enforced ModelPrediction safety."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext


VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def load_migration(revision: str):
    matches = list(VERSIONS.glob(f"{revision}_*.py"))
    assert len(matches) == 1
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", matches[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MIGRATION_0018 = load_migration("0018")
MIGRATION_0019 = load_migration("0019")


def run_upgrade(connection, migration=MIGRATION_0018):
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        migration.upgrade()


def run_downgrade(connection, migration):
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        migration.downgrade()


def prediction_table(engine):
    with engine.begin() as connection:
        connection.execute(sa.text(
            "CREATE TABLE model_predictions ("
            "id INTEGER PRIMARY KEY, stake FLOAT NOT NULL, side VARCHAR(8) NOT NULL, "
            "p_raw FLOAT, p_cal FLOAT, p_implied_novig FLOAT, odds FLOAT, "
            "edge_pct FLOAT, result VARCHAR(6), calibrated BOOLEAN NOT NULL, "
            "outlier BOOLEAN NOT NULL)"
        ))


def legacy_nullable_prediction_table(engine):
    with engine.begin() as connection:
        connection.execute(sa.text(
            "CREATE TABLE model_predictions ("
            "id INTEGER PRIMARY KEY, match_id INTEGER, match_date DATETIME, "
            "market VARCHAR(12), side VARCHAR(8), calibrated BOOLEAN, stake FLOAT, "
            "outlier BOOLEAN, flags JSON, updated_at DATETIME)"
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


def test_migration_0019_enforces_all_required_columns_not_null_and_downgrades():
    engine = sa.create_engine("sqlite:///:memory:")
    legacy_nullable_prediction_table(engine)
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO model_predictions "
            "(id,match_id,match_date,market,side,calibrated,stake,outlier,flags,updated_at) "
            "VALUES (1,10,'2026-12-30 12:00:00','spread','home',0,0,0,'[]','2026-12-30 12:00:00')"
        ))
        run_upgrade(connection, MIGRATION_0019)
        columns = {item["name"]: item for item in sa.inspect(connection).get_columns("model_predictions")}
        for name in MIGRATION_0019.REQUIRED:
            assert columns[name]["nullable"] is False

        names = list(MIGRATION_0019.REQUIRED)
        values = {
            "id": 2, "match_id": 10, "match_date": "2026-12-30 12:00:00",
            "market": "spread", "side": "home", "calibrated": 0,
            "stake": 0.0, "outlier": 0, "flags": "[]",
            "updated_at": "2026-12-30 12:00:00",
        }
        statement = sa.text(
            "INSERT INTO model_predictions (id," + ",".join(names) + ") VALUES (:id," +
            ",".join(":" + name for name in names) + ")"
        )
        for index, name in enumerate(names, start=3):
            attempt = dict(values, id=index)
            attempt[name] = None
            with pytest.raises(sa.exc.IntegrityError):
                connection.execute(statement, attempt)

        run_downgrade(connection, MIGRATION_0019)
        columns = {item["name"]: item for item in sa.inspect(connection).get_columns("model_predictions")}
        assert all(columns[name]["nullable"] for name in MIGRATION_0019.REQUIRED)
    engine.dispose()


def test_migration_0019_refuses_existing_nulls_without_mutating_schema():
    engine = sa.create_engine("sqlite:///:memory:")
    legacy_nullable_prediction_table(engine)
    with engine.begin() as connection:
        connection.execute(sa.text(
            "INSERT INTO model_predictions "
            "(id,match_id,match_date,market,side,calibrated,stake,outlier,flags,updated_at) "
            "VALUES (1,10,'2026-12-30 12:00:00','spread',NULL,0,0,0,'[]','2026-12-30 12:00:00')"
        ))
    with pytest.raises(RuntimeError, match="existing NULL values"):
        with engine.begin() as connection:
            run_upgrade(connection, MIGRATION_0019)
    with engine.connect() as connection:
        columns = {item["name"]: item for item in sa.inspect(connection).get_columns("model_predictions")}
        assert columns["side"]["nullable"] is True
    engine.dispose()



def test_migration_0019_downgrade_preserves_preexisting_not_null_columns():
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.execute(sa.text(
            "CREATE TABLE model_predictions ("
            "id INTEGER PRIMARY KEY, match_id INTEGER NOT NULL, "
            "match_date DATETIME, market VARCHAR(12), side VARCHAR(8), "
            "calibrated BOOLEAN, stake FLOAT, outlier BOOLEAN, "
            "flags JSON, updated_at DATETIME)"
        ))
        connection.execute(sa.text(
            "INSERT INTO model_predictions "
            "(id,match_id,match_date,market,side,calibrated,stake,outlier,flags,updated_at) "
            "VALUES (1,10,'2026-12-30 12:00:00','spread','home',0,0,0,'[]','2026-12-30 12:00:00')"
        ))
        run_upgrade(connection, MIGRATION_0019)
        columns = {
            item["name"]: item
            for item in sa.inspect(connection).get_columns("model_predictions")
        }
        assert all(not columns[name]["nullable"] for name in MIGRATION_0019.REQUIRED)

        run_downgrade(connection, MIGRATION_0019)
        columns = {
            item["name"]: item
            for item in sa.inspect(connection).get_columns("model_predictions")
        }
        assert columns["match_id"]["nullable"] is False
        assert all(
            columns[name]["nullable"]
            for name in MIGRATION_0019.REQUIRED
            if name != "match_id"
        )
        assert "_alembic_0019_model_prediction_nullable" not in sa.inspect(connection).get_table_names()
    engine.dispose()
