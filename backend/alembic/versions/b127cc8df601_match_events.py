"""Compressed Riot event summaries for match reviews."""
import sqlalchemy as sa
from alembic import op

revision = "b127cc8df601"
down_revision = "a8137b80c142"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("SET LOCAL lock_timeout = '4s'")
    op.add_column("matches", sa.Column("review_events", sa.LargeBinary(), nullable=True))


def downgrade():
    op.drop_column("matches", "review_events")
