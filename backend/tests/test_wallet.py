import asyncio
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from sqlalchemy import delete, func, select

from backend.app.database import open_database
from backend.app.schema import daily_rewards, transactions, users, wallet_commands
from backend.app.wallet import Wallet


class WalletTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.engine = await self.enterAsyncContext(open_database(Path(directory)))
        self.wallet = Wallet(self.engine)
        self.user = secrets.randbits(62) + 1
        await self.wallet.register(self.user, "Player")

    async def asyncTearDown(self) -> None:
        async with self.engine.begin() as connection:
            await connection.execute(delete(daily_rewards).where(daily_rewards.c.user_id == self.user))
            await connection.execute(delete(wallet_commands).where(wallet_commands.c.user_id == self.user))
            await connection.execute(delete(transactions).where(transactions.c.user_id == self.user))
            await connection.execute(delete(users).where(users.c.telegram_id == self.user))

    async def test_100_concurrent_bets_cannot_overspend(self) -> None:
        results = await asyncio.gather(*(
            self.wallet.debit(self.user, 1_000, f"bet-{index}") for index in range(100)
        ))
        self.assertEqual(sum(balance is not None for balance in results), 10)
        self.assertEqual(await self.wallet.balance(self.user), 0)
        async with self.engine.connect() as connection:
            total = await connection.scalar(select(func.sum(transactions.c.amount)).where(
                transactions.c.user_id == self.user,
            ))
        self.assertEqual(total, 0)

    async def test_retry_returns_original_outcome_and_conflicting_key_fails(self) -> None:
        outcomes = await asyncio.gather(*(self.wallet.debit(self.user, 250, "retry") for _ in range(10)))
        self.assertEqual(outcomes, [9_750] * 10)
        self.assertEqual(await self.wallet.register(self.user, "Renamed"), 9_750)
        with self.assertRaises(ValueError):
            await self.wallet.debit(self.user, 100, "retry")

    async def test_rescue_requires_low_balance_and_observes_cooldown(self) -> None:
        self.assertIsNone(await self.wallet.rescue(self.user, "too-early"))
        self.assertEqual(await self.wallet.debit(self.user, 9_950, "stake"), 50)
        self.assertEqual(await self.wallet.rescue(self.user, "rescue"), 1_050)
        self.assertEqual(await self.wallet.debit(self.user, 1_000, "second-stake"), 50)
        self.assertIsNone(await self.wallet.rescue(self.user, "cooldown"))
        self.assertEqual(await self.wallet.rescue(self.user, "rescue"), 1_050)

    async def test_daily_reward_is_atomic_and_missed_day_resets_streak(self) -> None:
        day = 20_000
        with patch("backend.app.wallet.time", return_value=day * 86_400):
            results = await asyncio.gather(*(self.wallet.claim_daily(self.user) for _ in range(8)))
        claims = [result for result in results if result is not None]
        self.assertEqual(len(claims), 1)
        self.assertEqual((claims[0].amount, claims[0].streak, claims[0].balance), (250, 1, 10_250))
        for offset in range(1, 8):
            with patch("backend.app.wallet.time", return_value=(day + offset) * 86_400):
                claim = await self.wallet.claim_daily(self.user)
                self.assertEqual(claim.streak, min(7, offset + 1))
        with patch("backend.app.wallet.time", return_value=(day + 9) * 86_400):
            self.assertEqual((await self.wallet.claim_daily(self.user)).streak, 1)
