"""Create users, the RC ledger and idempotent wallet commands."""

import sqlalchemy as sa
from alembic import op

revision = "0001_wallet"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("telegram_id", sa.BigInteger, primary_key=True, autoincrement=False),
        sa.Column("username", sa.String(64)),
        sa.Column("first_name", sa.String(256), nullable=False),
        sa.Column("balance", sa.BigInteger, nullable=False),
        sa.Column("level", sa.Integer, nullable=False, server_default="1"),
        sa.Column("xp", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("settings", sa.JSON, nullable=False, server_default="{}"),
        sa.Column("is_banned", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.BigInteger, nullable=False),
        sa.Column("last_seen", sa.BigInteger, nullable=False),
        sa.CheckConstraint("balance >= 0", name="ck_users_balance_nonnegative"),
    )
    op.create_table(
        "transactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), nullable=False),
        sa.Column("amount", sa.BigInteger, nullable=False),
        sa.Column("type", sa.String(32), nullable=False),
        sa.Column("game", sa.String(32)),
        sa.Column("ref_id", sa.String(128)),
        sa.Column("balance_after", sa.BigInteger, nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False, unique=True),
        sa.Column("created_at", sa.BigInteger, nullable=False),
        sa.CheckConstraint("balance_after >= 0", name="ck_transactions_balance_nonnegative"),
    )
    op.create_index("ix_transactions_history", "transactions", ["user_id", "created_at", "id"])
    op.create_table(
        "wallet_commands",
        sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True),
        sa.Column("request_key", sa.String(128), primary_key=True),
        sa.Column("operation", sa.String(32), nullable=False),
        sa.Column("amount", sa.BigInteger, nullable=False),
        sa.Column("balance_after", sa.BigInteger),
    )


def downgrade() -> None:
    op.drop_table("wallet_commands")
    op.drop_table("transactions")
    op.drop_table("users")
