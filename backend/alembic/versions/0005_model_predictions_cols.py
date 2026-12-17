"""model_predictions: sport y league (registro obligatorio P14)."""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("model_predictions")}
    if "sport" not in cols:
        op.add_column("model_predictions", sa.Column("sport", sa.String(4), nullable=True))
    if "league" not in cols:
        op.add_column("model_predictions", sa.Column("league", sa.String(24), nullable=True))


def downgrade():
    op.drop_column("model_predictions", "league")
    op.drop_column("model_predictions", "sport")
