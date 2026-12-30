"""Persist seed commitments and control when they can be revealed."""

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from time import time
from uuid import uuid4

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from backend.app.database import write_transaction
from backend.app.fairness import (
    CLIENT_SEED,
    MAX_COUNTER,
    commitment,
    draw,
    new_server_seed,
)
from backend.app.schema import fairness_rounds, fairness_seeds, player_fairness, users


class PendingRoundsError(ValueError):
    """A seed cannot be revealed while its outcomes are still in play."""


@dataclass(frozen=True)
class SeedProof:
    id: str
    commitment: str
    client_seed: str
    next_nonce: int
    revealed_at: int | None
    server_seed: str | None


@dataclass(frozen=True)
class Rotation:
    revealed: SeedProof
    active: SeedProof


@dataclass(frozen=True)
class RoundDraw:
    seed_id: str
    nonce: int
    client_seed: str
    _value_at: Callable[[int], int] = field(repr=False)

    def value(self, cursor: int = 0) -> int:
        return self._value_at(cursor)


def public_proof(row) -> SeedProof:
    return SeedProof(
        id=row.id, commitment=row.commitment, client_seed=row.client_seed, next_nonce=row.next_nonce,
        revealed_at=row.revealed_at, server_seed=row.server_seed if row.revealed_at is not None else None,
    )


class Fairness:
    def __init__(self, database: AsyncEngine) -> None:
        self.database = database

    async def active(self, user_id: int) -> SeedProof:
        async with write_transaction(self.database) as connection:
            return public_proof(await self.active_locked(connection, user_id))

    async def proof(self, seed_id: str) -> SeedProof | None:
        async with self.database.connect() as connection:
            row = (await connection.execute(
                select(fairness_seeds).where(fairness_seeds.c.id == seed_id)
            )).one_or_none()
        return public_proof(row) if row else None

    async def rotate(self, user_id: int, client_seed: str | None = None) -> Rotation:
        if client_seed is not None and not CLIENT_SEED.fullmatch(client_seed):
            raise ValueError("Invalid client seed")
        async with write_transaction(self.database) as connection:
            old = await self.active_locked(connection, user_id)
            if old.pending_rounds:
                raise PendingRoundsError("Finish pending rounds before rotating the seed")
            revealed = (await connection.execute(
                update(fairness_seeds).where(fairness_seeds.c.id == old.id).values(
                    revealed_at=int(time()),
                ).returning(*fairness_seeds.c)
            )).one()
            new = await self.create_seed(connection, user_id, client_seed or old.client_seed)
            await connection.execute(
                update(player_fairness).where(player_fairness.c.user_id == user_id).values(active_seed_id=new.id)
            )
            return Rotation(public_proof(revealed), public_proof(new))

    async def reserve(self, connection: AsyncConnection, user_id: int, seed_id: str) -> RoundDraw:
        """Reserve inside the same write transaction that accepts the game round."""
        active = await self.active_locked(connection, user_id)
        if active.id != seed_id:
            raise ValueError("Commitment changed; refresh before placing a bet")
        if active.next_nonce >= MAX_COUNTER:
            raise ValueError("Rotate the seed before placing another bet")
        await connection.execute(insert(fairness_rounds).values(
            seed_id=active.id, nonce=active.next_nonce, finished=False,
        ))
        await connection.execute(update(fairness_seeds).where(fairness_seeds.c.id == active.id).values(
            next_nonce=fairness_seeds.c.next_nonce + 1,
            pending_rounds=fairness_seeds.c.pending_rounds + 1,
        ))
        return RoundDraw(active.id, active.next_nonce, active.client_seed,
                         partial(draw, active.server_seed, active.client_seed, active.next_nonce))

    async def finish(self, connection: AsyncConnection, user_id: int, seed_id: str, nonce: int) -> bool:
        """Mark a draw terminal inside the transaction that settles or voids the round."""
        await self.lock_user(connection, user_id)
        owned_seed = select(fairness_seeds.c.id).where(
            fairness_seeds.c.user_id == user_id, fairness_seeds.c.id == seed_id,
        ).exists()
        finished = await connection.scalar(update(fairness_rounds).where(
            owned_seed, fairness_rounds.c.seed_id == seed_id, fairness_rounds.c.nonce == nonce,
            ~fairness_rounds.c.finished,
        ).values(finished=True).returning(fairness_rounds.c.nonce))
        if finished is None:
            return False
        await connection.execute(update(fairness_seeds).where(fairness_seeds.c.id == seed_id).values(
            pending_rounds=fairness_seeds.c.pending_rounds - 1,
        ))
        return True

    @staticmethod
    async def lock_user(connection: AsyncConnection, user_id: int) -> None:
        owner = await connection.scalar(select(users.c.telegram_id).where(
            users.c.telegram_id == user_id,
        ).with_for_update())
        if owner is None:
            raise LookupError("Unknown player")

    async def active_locked(self, connection: AsyncConnection, user_id: int):
        await self.lock_user(connection, user_id)
        active_id = select(player_fairness.c.active_seed_id).where(player_fairness.c.user_id == user_id)
        row = (await connection.execute(
            select(fairness_seeds).where(fairness_seeds.c.id == active_id.scalar_subquery())
        )).one_or_none()
        if row is None:
            row = await self.create_seed(connection, user_id, uuid4().hex)
            await connection.execute(insert(player_fairness).values(user_id=user_id, active_seed_id=row.id))
        return row

    @staticmethod
    async def create_seed(connection: AsyncConnection, user_id: int, client_seed: str):
        secret = new_server_seed()
        return (await connection.execute(insert(fairness_seeds).values(
            id=str(uuid4()), user_id=user_id, server_seed=secret, commitment=commitment(secret),
            client_seed=client_seed, next_nonce=0, pending_rounds=0,
        ).returning(*fairness_seeds.c))).one()
