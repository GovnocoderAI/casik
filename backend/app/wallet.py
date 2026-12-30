"""Atomic balance mutations and their append-only RC ledger."""

from dataclasses import dataclass
from time import time
from uuid import uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.database import write_transaction
from backend.app.schema import daily_rewards, transactions, users, wallet_commands

START_BALANCE = 10_000
RESCUE_REWARD = 1_000
RESCUE_COOLDOWN = 6 * 60 * 60
MAX_RC = (1 << 63) - 1
DAILY_REWARDS = (250, 350, 450, 550, 650, 800, 1_000)


@dataclass(frozen=True)
class DailyClaim:
    amount: int
    balance: int
    streak: int


class Wallet:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.sqlite = engine.dialect.name == "sqlite"
        self.insert_once = sqlite_insert if self.sqlite else pg_insert

    async def balance(self, user_id: int) -> int | None:
        async with self.engine.connect() as connection:
            return await connection.scalar(select(users.c.balance).where(users.c.telegram_id == user_id))

    async def register(self, user_id: int, first_name: str, username: str | None = None) -> int:
        now = int(time())
        async with write_transaction(self.engine) as connection:
            created = await connection.scalar(
                self.insert_once(users).values(
                    telegram_id=user_id, first_name=first_name, username=username,
                    balance=START_BALANCE, created_at=now, last_seen=now,
                ).on_conflict_do_nothing(index_elements=[users.c.telegram_id]).returning(users.c.telegram_id)
            )
            if created is not None:
                await self.record(connection, user_id, START_BALANCE, "registration", START_BALANCE, "welcome", now)
                return START_BALANCE
            return (await connection.execute(
                update(users).where(users.c.telegram_id == user_id).values(
                    username=username, first_name=first_name, last_seen=now,
                ).returning(users.c.balance)
            )).scalar_one()

    async def debit(self, user_id: int, amount: int, key: str) -> int | None:
        return await self.apply(user_id, -amount, key, "bet") if 0 < amount <= MAX_RC else None

    async def credit(self, user_id: int, amount: int, key: str) -> int | None:
        return await self.apply(user_id, amount, key, "payout") if 0 < amount <= MAX_RC else None

    async def rescue(self, user_id: int, key: str) -> int | None:
        return await self.apply(user_id, RESCUE_REWARD, key, "rescue")

    async def profile(self, user_id: int):
        async with self.engine.connect() as connection:
            return (await connection.execute(select(
                users.c.first_name, users.c.balance, users.c.level, users.c.xp,
            ).where(users.c.telegram_id == user_id))).one_or_none()

    async def access(self, user_id: int) -> tuple[bool, str | None]:
        async with self.engine.connect() as connection:
            account = (await connection.execute(select(users.c.is_banned, users.c.settings).where(
                users.c.telegram_id == user_id,
            ))).one_or_none()
        return (account.is_banned, account.settings.get("language")) if account else (False, None)

    async def set_language(self, user_id: int, language: str) -> bool:
        if language not in ("ru", "en"):
            raise ValueError("Unsupported language")
        target = users.c.telegram_id == user_id
        async with write_transaction(self.engine) as connection:
            settings = await connection.scalar(select(users.c.settings).where(target).with_for_update())
            if settings is None:
                return False
            await connection.execute(update(users).where(target).values(settings={**settings, "language": language}))
        return True

    async def claim_daily(self, user_id: int) -> DailyClaim | None:
        target = users.c.telegram_id == user_id
        async with write_transaction(self.engine) as connection:
            account = (await connection.execute(select(users.c.balance, users.c.is_banned).where(
                target,
            ).with_for_update())).one_or_none()
            if account is None:
                raise LookupError("Unknown wallet")
            now = int(time())
            day = now // 86_400
            previous = (await connection.execute(select(daily_rewards.c.day, daily_rewards.c.streak).where(
                daily_rewards.c.user_id == user_id,
            ))).one_or_none()
            if account.is_banned or (previous and previous.day >= day):
                return None
            streak = min(previous.streak + 1, 7) if previous and previous.day == day - 1 else 1
            amount = DAILY_REWARDS[streak - 1]
            if account.balance > MAX_RC - amount:
                return None
            balance = account.balance + amount
            await connection.execute(update(users).where(target).values(balance=balance))
            await connection.execute(self.insert_once(daily_rewards).values(
                user_id=user_id, day=day, streak=streak,
            ).on_conflict_do_update(index_elements=[daily_rewards.c.user_id], set_={"day": day, "streak": streak}))
            await self.record(connection, user_id, amount, "daily", balance, str(day), now)
            return DailyClaim(amount, balance, streak)

    async def apply(self, user_id: int, amount: int, key: str, operation: str) -> int | None:
        if not key or len(key) > 128:
            raise ValueError("Invalid wallet request key")
        now = int(time())
        target = users.c.telegram_id == user_id
        request = (wallet_commands.c.user_id == user_id, wallet_commands.c.request_key == key)
        async with write_transaction(self.engine) as connection:
            owner = await connection.scalar(select(users.c.telegram_id).where(target).with_for_update())
            if owner is None:
                raise LookupError("Unknown wallet")
            previous = (await connection.execute(select(wallet_commands).where(*request))).one_or_none()
            if previous is not None:
                if previous.operation != operation or previous.amount != amount:
                    raise ValueError("Wallet request key already used with different parameters")
                return previous.balance_after

            constraint = users.c.balance >= -amount if amount < 0 else users.c.balance <= MAX_RC - amount
            if operation == "rescue":
                recent_rescue = select(transactions.c.id).where(
                    transactions.c.user_id == user_id, transactions.c.type == "rescue",
                    transactions.c.created_at > now - RESCUE_COOLDOWN,
                ).exists()
                constraint = constraint & (users.c.balance < 100) & ~recent_rescue

            balance = await connection.scalar(
                update(users).where(target, constraint, ~users.c.is_banned).values(
                    balance=users.c.balance + amount,
                ).returning(users.c.balance)
            )
            await connection.execute(insert(wallet_commands).values(
                user_id=user_id, request_key=key, operation=operation, amount=amount, balance_after=balance,
            ))
            if balance is not None:
                await self.record(connection, user_id, amount, operation, balance, key, now)
            return balance

    @staticmethod
    async def record(connection, user_id, amount, operation, balance, key, now, *, game=None, ref_id=None) -> None:
        await connection.execute(insert(transactions).values(
            id=str(uuid4()), user_id=user_id, amount=amount, type=operation,
            balance_after=balance, idempotency_key=f"{user_id}:{operation}:{key}", created_at=now,
            game=game, ref_id=ref_id,
        ))
