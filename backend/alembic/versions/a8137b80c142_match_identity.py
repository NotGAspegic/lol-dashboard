"""Preserve platform match identity, participant slots and final inventory."""
import sqlalchemy as sa
from alembic import op

revision = "a8137b80c142"
down_revision = "f1c6b7d3e890"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '4s'")
    op.add_column("matches", sa.Column("riot_match_id", sa.String(40)))
    op.create_unique_constraint("uq_match_riot_id", "matches", ["riot_match_id"])
    # Allocate a local URL key only when the numeric part already belongs to another platform.
    op.execute("CREATE SEQUENCE match_collision_id START 100000000000000 MAXVALUE 9007199254740991")
    op.add_column("match_participants", sa.Column("riot_slot", sa.SmallInteger()))
    op.add_column("match_participants", sa.Column("items", sa.ARRAY(sa.Integer())))


def downgrade():
    op.drop_column("match_participants", "items")
    op.drop_column("match_participants", "riot_slot")
    op.execute("DROP SEQUENCE match_collision_id")
    op.drop_column("matches", "riot_match_id")
