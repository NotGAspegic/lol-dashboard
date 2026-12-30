"""Encourage lossless compression of perks alongside challenges on new rows."""

from alembic import op

revision = "f1c6b7d3e890"
down_revision = "e37fd48c50ab"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.execute("ALTER TABLE match_participants SET (toast_tuple_target = 900)")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.execute("ALTER TABLE match_participants RESET (toast_tuple_target)")
