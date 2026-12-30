import asyncio
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from sqlalchemy import delete, func, select

from backend.app.database import open_database
from backend.app.dice import Dice, DiceBet, roll_dice
from backend.app.fairness import DRAW_SPACE, draw
from backend.app.fairness_store import Fairness, RoundDraw
from backend.app.schema import (
    dice_bets,
    fairness_rounds,
    fairness_seeds,
    player_fairness,
    transactions,
    users,
)
from backend.app.wallet import Wallet


class DiceTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.engine = await self.enterAsyncContext(open_database(Path(directory)))
        self.fairness = Fairness(self.engine)
        self.dice = Dice(self.engine, self.fairness)
        self.wallet = Wallet(self.engine)
        self.user = secrets.randbits(62) + 1
        await self.wallet.register(self.user, "Player")

    async def asyncTearDown(self) -> None:
        seed_ids = select(fairness_seeds.c.id).where(fairness_seeds.c.user_id == self.user)
        async with self.engine.begin() as connection:
            await connection.execute(delete(dice_bets).where(dice_bets.c.user_id == self.user))
            await connection.execute(delete(fairness_rounds).where(fairness_rounds.c.seed_id.in_(seed_ids)))
            await connection.execute(delete(player_fairness).where(player_fairness.c.user_id == self.user))
            await connection.execute(delete(fairness_seeds).where(fairness_seeds.c.user_id == self.user))
            await connection.execute(delete(transactions).where(transactions.c.user_id == self.user))
            await connection.execute(delete(users).where(users.c.telegram_id == self.user))

    async def test_concurrent_replay_settles_once_and_result_can_be_verified(self) -> None:
        seed = await self.fairness.active(self.user)
        bet = DiceBet(100, "over", 50)
        results = await asyncio.gather(*(self.dice.play(self.user, "quote", seed.id, bet) for _ in range(8)))
        result = results[0]
        self.assertIsNotNone(result)
        self.assertEqual(results, [result] * 8)
        self.assertEqual(result.balance, 9_900 + result.payout)
        self.assertEqual(await self.wallet.balance(self.user), result.balance)
        rotation = await self.fairness.rotate(self.user)
        proof = rotation.revealed
        self.assertEqual(proof.next_nonce, 1)
        source = RoundDraw(seed.id, result.nonce, proof.client_seed, lambda cursor: draw(
            proof.server_seed, proof.client_seed, result.nonce, cursor,
        ))
        self.assertEqual(roll_dice(source), result.roll)
        self.assertEqual(bet.payout(result.roll), result.payout)
        with self.assertRaises(ValueError):
            await self.dice.play(self.user, "stale", seed.id, bet)
        self.assertEqual(await self.wallet.balance(self.user), result.balance)
        self.assertIsNone(await self.dice.play(self.user, "unfunded", rotation.active.id, DiceBet(100_000, "under", 50)))
        self.assertEqual((await self.fairness.active(self.user)).next_nonce, 0)
        async with self.engine.connect() as connection:
            debits = await connection.scalar(select(func.count()).select_from(transactions).where(
                transactions.c.user_id == self.user, transactions.c.type == "dice_bet",
            ))
        self.assertEqual(debits, 1)

    def test_uniform_mapping_and_exact_payout(self) -> None:
        values = [DRAW_SPACE - 1, 197]
        source = RoundDraw("seed", 0, "client", values.__getitem__)
        self.assertEqual(roll_dice(source), 97)
        for side in ("under", "over"):
            for chance in range(1, 96):
                bet = DiceBet(100, side, chance)
                payouts = [bet.payout(roll) for roll in range(100)]
                self.assertEqual(sum(value > 0 for value in payouts), chance)
                self.assertEqual(sum(payouts), (9_700 // chance) * chance)
