"""Store settled Dice bets and their request receipts."""

import sqlalchemy as sa
from alembic import op

revision = "0004_dice"
down_revision = "0003_daily_rewards"


def upgrade() -> None:
    op.create_table(
        "dice_bets",
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
        sa.Column("request_key", sa.String(128), primary_key=True),
        sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
        sa.Column("nonce", sa.BigInteger, nullable=False),
        sa.Column("stake", sa.BigInteger, nullable=False),
        sa.Column("side", sa.String(5), nullable=False),
        sa.Column("chance", sa.Integer, nullable=False),
        sa.Column("roll", sa.Integer, nullable=False),
        sa.Column("payout", sa.BigInteger, nullable=False),
        sa.Column("balance", sa.BigInteger, nullable=False),
        sa.Column("rules_version", sa.Integer, nullable=False),
        sa.UniqueConstraint("seed_id", "nonce"),
    )


def downgrade() -> None:
    op.drop_table("dice_bets")
