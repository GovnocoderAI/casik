import asyncio
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from sqlalchemy import delete, select

from backend.app.database import open_database, write_transaction
from backend.app.fairness import commitment, draw
from backend.app.fairness_store import Fairness, PendingRoundsError
from backend.app.schema import (
    fairness_rounds,
    fairness_seeds,
    player_fairness,
    transactions,
    users,
)
from backend.app.wallet import Wallet


class SeedStoreTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        directory = self.enterContext(TemporaryDirectory())
        self.engine = await self.enterAsyncContext(open_database(Path(directory)))
        self.store = Fairness(self.engine)
        self.user = secrets.randbits(62) + 1
        await Wallet(self.engine).register(self.user, "Player")

    async def asyncTearDown(self) -> None:
        seed_ids = select(fairness_seeds.c.id).where(fairness_seeds.c.user_id == self.user)
        async with self.engine.begin() as connection:
            await connection.execute(delete(fairness_rounds).where(fairness_rounds.c.seed_id.in_(seed_ids)))
            await connection.execute(delete(player_fairness).where(player_fairness.c.user_id == self.user))
            await connection.execute(delete(fairness_seeds).where(fairness_seeds.c.user_id == self.user))
            await connection.execute(delete(transactions).where(transactions.c.user_id == self.user))
            await connection.execute(delete(users).where(users.c.telegram_id == self.user))

    async def test_rotation_hides_active_secret_and_reveals_completed_draw(self) -> None:
        first = await self.store.active(self.user)
        self.assertIsNone((await self.store.proof(first.id)).server_seed)
        async with write_transaction(self.engine) as connection:
            round_draw = await self.store.reserve(connection, self.user, first.id)
        with self.assertRaises(PendingRoundsError):
            await self.store.rotate(self.user)
        async with write_transaction(self.engine) as connection:
            self.assertTrue(await self.store.finish(connection, self.user, first.id, round_draw.nonce))
            self.assertFalse(await self.store.finish(connection, self.user, first.id, round_draw.nonce))
        rotation = await self.store.rotate(self.user, "new_seed")
        self.assertIsNone(rotation.active.server_seed)
        self.assertEqual(rotation.active.client_seed, "new_seed")
        self.assertEqual(rotation.active.next_nonce, 0)
        revealed = await self.store.proof(first.id)
        self.assertEqual(commitment(revealed.server_seed), first.commitment)
        self.assertEqual(draw(revealed.server_seed, revealed.client_seed, round_draw.nonce, 4), round_draw.value(4))
        async with write_transaction(self.engine) as connection:
            with self.assertRaises(ValueError):
                await self.store.reserve(connection, self.user, first.id)

    async def test_concurrent_rounds_receive_unique_nonces(self) -> None:
        seed = await self.store.active(self.user)

        async def reserve():
            async with write_transaction(self.engine) as connection:
                return (await self.store.reserve(connection, self.user, seed.id)).nonce

        nonces = await asyncio.gather(*(reserve() for _ in range(12)))
        self.assertEqual(sorted(nonces), list(range(12)))

    async def test_failed_game_transaction_does_not_consume_nonce(self) -> None:
        seed = await self.store.active(self.user)
        with self.assertRaisesRegex(RuntimeError, "game aborted"):
            async with write_transaction(self.engine) as connection:
                await self.store.reserve(connection, self.user, seed.id)
                raise RuntimeError("game aborted")
        self.assertEqual((await self.store.active(self.user)).next_nonce, 0)
        self.assertIsNotNone((await self.store.rotate(self.user)).revealed.server_seed)
