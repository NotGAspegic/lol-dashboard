"""Compact match lookups without changing any stored match data."""

from alembic import op

revision = "e37fd48c50ab"
down_revision = "c0d7e1a5f2ab"
branch_labels = None
depends_on = None

FRAMES = "match_timeline_frames"
PAIR = "ix_match_timeline_frames_match_id_participant_id"
BY_MINUTE = "ix_match_timeline_frames_match_id_participant_id_minute"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    # Build first so the old lookup stays available until the new one is ready.
    op.create_index(PAIR, FRAMES, ["match_id", "participant_id"])
    op.drop_index(BY_MINUTE, table_name=FRAMES)
    # Both composite participant indexes already start with puuid.
    op.drop_index("ix_match_participants_puuid", table_name="match_participants")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '3s'")
    op.create_index(BY_MINUTE, FRAMES, ["match_id", "participant_id", "minute"])
    op.create_index("ix_match_participants_puuid", "match_participants", ["puuid"])
    op.drop_index(PAIR, table_name=FRAMES)
