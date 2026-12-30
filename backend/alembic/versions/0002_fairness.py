"""Persist per-player seed commitments and outstanding draws."""

import sqlalchemy as sa
from alembic import op

revision = "0002_fairness"
down_revision = "0001_wallet"


def upgrade() -> None:
    op.create_table(
        "fairness_seeds",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), nullable=False),
        sa.Column("server_seed", sa.String(64), nullable=False),
        sa.Column("commitment", sa.String(64), nullable=False),
        sa.Column("client_seed", sa.String(128), nullable=False),
        sa.Column("next_nonce", sa.BigInteger, nullable=False),
        sa.Column("pending_rounds", sa.BigInteger, nullable=False),
        sa.Column("revealed_at", sa.BigInteger),
        sa.CheckConstraint("next_nonce >= 0 AND pending_rounds >= 0", name="ck_fairness_counters"),
    )
    op.create_index("ix_fairness_seeds_user_id", "fairness_seeds", ["user_id"])
    op.create_table(
        "player_fairness",
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
        sa.Column("active_seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
    )
    op.create_table(
        "fairness_rounds",
        sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), primary_key=True),
        sa.Column("nonce", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("finished", sa.Boolean, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("fairness_rounds")
    op.drop_table("player_fairness")
    op.drop_table("fairness_seeds")
