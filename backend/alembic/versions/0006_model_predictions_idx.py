"""model_predictions: índices por fecha/deporte y flags JSONB (idempotente)."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    b = op.get_bind()
    insp = sa.inspect(b)
    if "model_predictions" not in insp.get_table_names():
        return
    if b.dialect.name == "postgresql":
        op.execute("CREATE INDEX IF NOT EXISTS ix_model_predictions_date ON model_predictions (match_date)")
        op.execute("CREATE INDEX IF NOT EXISTS ix_model_predictions_sport_date ON model_predictions (sport, match_date)")
        op.execute("ALTER TABLE model_predictions ALTER COLUMN flags TYPE JSONB USING flags::jsonb")
    else:
        op.execute("CREATE INDEX IF NOT EXISTS ix_model_predictions_sport_date ON model_predictions (sport, match_date)")


def downgrade():
    op.execute("DROP INDEX IF EXISTS ix_model_predictions_sport_date")
    op.execute("DROP INDEX IF EXISTS ix_model_predictions_date")
