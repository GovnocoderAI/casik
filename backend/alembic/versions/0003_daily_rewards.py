"""Persist the last UTC daily claim and streak."""

import sqlalchemy as sa
from alembic import op

revision = "0003_daily_rewards"
down_revision = "0002_fairness"


def upgrade() -> None:
    op.create_table(
        "daily_rewards",
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
        sa.Column("day", sa.Integer, nullable=False),
        sa.Column("streak", sa.Integer, nullable=False),
        sa.CheckConstraint("streak BETWEEN 1 AND 7", name="ck_daily_streak"),
    )


def downgrade() -> None:
    op.drop_table("daily_rewards")
