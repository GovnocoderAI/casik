"""SQL tables used by the wallet in both storage modes."""

import sqlalchemy as sa

metadata = sa.MetaData()

users = sa.Table(
    "users", metadata,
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

transactions = sa.Table(
    "transactions", metadata,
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
    sa.Index("ix_transactions_history", "user_id", "created_at", "id"),
)

wallet_commands = sa.Table(
    "wallet_commands", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True),
    sa.Column("request_key", sa.String(128), primary_key=True),
    sa.Column("operation", sa.String(32), nullable=False),
    sa.Column("amount", sa.BigInteger, nullable=False),
    sa.Column("balance_after", sa.BigInteger),
)

fairness_seeds = sa.Table(
    "fairness_seeds", metadata,
    sa.Column("id", sa.String(36), primary_key=True),
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), nullable=False, index=True),
    sa.Column("server_seed", sa.String(64), nullable=False),
    sa.Column("commitment", sa.String(64), nullable=False),
    sa.Column("client_seed", sa.String(128), nullable=False),
    sa.Column("next_nonce", sa.BigInteger, nullable=False),
    sa.Column("pending_rounds", sa.BigInteger, nullable=False),
    sa.Column("revealed_at", sa.BigInteger),
    sa.CheckConstraint("next_nonce >= 0 AND pending_rounds >= 0", name="ck_fairness_counters"),
)

player_fairness = sa.Table(
    "player_fairness", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
    sa.Column("active_seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
)

fairness_rounds = sa.Table(
    "fairness_rounds", metadata,
    sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), primary_key=True),
    sa.Column("nonce", sa.BigInteger, primary_key=True, autoincrement=False),
    sa.Column("finished", sa.Boolean, nullable=False),
)

daily_rewards = sa.Table(
    "daily_rewards", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
    sa.Column("day", sa.Integer, nullable=False),
    sa.Column("streak", sa.Integer, nullable=False),
    sa.CheckConstraint("streak BETWEEN 1 AND 7", name="ck_daily_streak"),
)

dice_bets = sa.Table(
    "dice_bets", metadata,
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

roulette_bets = sa.Table(
    "roulette_bets", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
    sa.Column("request_key", sa.String(128), primary_key=True),
    sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
    sa.Column("nonce", sa.BigInteger, nullable=False),
    sa.Column("stake", sa.BigInteger, nullable=False),
    sa.Column("choice", sa.String(5), nullable=False),
    sa.Column("roll", sa.Integer, nullable=False),
    sa.Column("payout", sa.BigInteger, nullable=False),
    sa.Column("balance", sa.BigInteger, nullable=False),
    sa.Column("rules_version", sa.Integer, nullable=False),
    sa.UniqueConstraint("seed_id", "nonce"),
)

slots_bets = sa.Table(
    "slots_bets", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
    sa.Column("request_key", sa.String(128), primary_key=True),
    sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
    sa.Column("nonce", sa.BigInteger, nullable=False),
    sa.Column("stake", sa.BigInteger, nullable=False),
    sa.Column("roll", sa.Integer, nullable=False),
    sa.Column("payout", sa.BigInteger, nullable=False),
    sa.Column("balance", sa.BigInteger, nullable=False),
    sa.Column("rules_version", sa.Integer, nullable=False),
    sa.UniqueConstraint("seed_id", "nonce"),
)

plinko_bets = sa.Table(
    "plinko_bets", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
    sa.Column("request_key", sa.String(128), primary_key=True),
    sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
    sa.Column("nonce", sa.BigInteger, nullable=False),
    sa.Column("stake", sa.BigInteger, nullable=False),
    sa.Column("rows", sa.Integer, nullable=False),
    sa.Column("risk", sa.String(6), nullable=False),
    sa.Column("roll", sa.Integer, nullable=False),
    sa.Column("payout", sa.BigInteger, nullable=False),
    sa.Column("balance", sa.BigInteger, nullable=False),
    sa.Column("rules_version", sa.Integer, nullable=False),
    sa.UniqueConstraint("seed_id", "nonce"),
)

wheel_bets = sa.Table(
    "wheel_bets", metadata,
    sa.Column("user_id", sa.BigInteger, sa.ForeignKey("users.telegram_id"), primary_key=True, autoincrement=False),
    sa.Column("request_key", sa.String(128), primary_key=True),
    sa.Column("seed_id", sa.String(36), sa.ForeignKey("fairness_seeds.id"), nullable=False),
    sa.Column("nonce", sa.BigInteger, nullable=False),
    sa.Column("stake", sa.BigInteger, nullable=False),
    sa.Column("free_day", sa.Integer),
    sa.Column("roll", sa.Integer, nullable=False),
    sa.Column("payout", sa.BigInteger, nullable=False),
    sa.Column("balance", sa.BigInteger, nullable=False),
    sa.Column("rules_version", sa.Integer, nullable=False),
    sa.UniqueConstraint("seed_id", "nonce"),
    sa.UniqueConstraint("user_id", "free_day"),
)
