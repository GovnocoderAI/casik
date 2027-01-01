"""Version 1 Dice: uniform integer rolls and atomic RC settlement."""

from dataclasses import dataclass
from time import time

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.database import write_transaction
from backend.app.fairness import DRAW_SPACE
from backend.app.fairness_store import Fairness, RoundDraw
from backend.app.plinko import PlinkoBet
from backend.app.roulette import RouletteBet
from backend.app.schema import (
    dice_bets,
    plinko_bets,
    roulette_bets,
    slots_bets,
    users,
    wheel_bets,
)
from backend.app.slots import SlotsBet
from backend.app.wallet import MAX_RC, Wallet
from backend.app.wheel import WheelBet

RULES_VERSION = 1
MIN_STAKE = 100
MAX_STAKE = 100_000


@dataclass(frozen=True)
class DiceBet:
    stake: int
    side: str
    chance: int

    def __post_init__(self) -> None:
        if not (MIN_STAKE <= self.stake <= MAX_STAKE and 1 <= self.chance <= 95 and self.side in ("under", "over")):
            raise ValueError("Invalid Dice bet")

    @property
    def winning_payout(self) -> int:
        return self.stake * 97 // self.chance

    def payout(self, roll: int) -> int:
        won = roll < self.chance if self.side == "under" else roll >= 100 - self.chance
        return self.winning_payout if won else 0


@dataclass(frozen=True)
class DiceResult:
    seed_id: str
    nonce: int
    roll: int
    payout: int
    balance: int
    rules_version: int


def roll_dice(source: RoundDraw) -> int:
    return uniform_roll(source, 100)


def uniform_roll(source: RoundDraw, size: int) -> int:
    limit = DRAW_SPACE - DRAW_SPACE % size
    cursor = 0
    while (value := source.value(cursor)) >= limit:
        cursor += 1
    return value % size


InstantBet = DiceBet | RouletteBet | SlotsBet | PlinkoBet | WheelBet


class Dice:
    def __init__(self, database: AsyncEngine, fairness: Fairness) -> None:
        self.database = database
        self.fairness = fairness
        self.wallet = Wallet(database)

    async def play(self, user_id: int, key: str, seed_id: str, bet: InstantBet) -> DiceResult | None:
        if not key or len(key) > 128:
            raise ValueError("Invalid game request key")
        if isinstance(bet, RouletteBet):
            table, game, size = roulette_bets, "roulette", 37
            parameters = {"choice": bet.choice}
        elif isinstance(bet, SlotsBet):
            table, game, size = slots_bets, "slots", 100_000
            parameters = {}
        elif isinstance(bet, PlinkoBet):
            table, game, size = plinko_bets, "plinko", 1 << bet.rows
            parameters = {"rows": bet.rows, "risk": bet.risk}
        elif isinstance(bet, WheelBet):
            table, game, size = wheel_bets, "wheel", len(bet.prizes)
            parameters = {}
        else:
            table, game, size = dice_bets, "dice", 100
            parameters = {"side": bet.side, "chance": bet.chance}
        target = users.c.telegram_id == user_id
        async with write_transaction(self.database) as connection:
            account = (await connection.execute(select(users.c.balance, users.c.is_banned).where(
                target,
            ).with_for_update())).one_or_none()
            if account is None:
                raise LookupError("Unknown player")
            if account.is_banned:
                return None
            previous = (await connection.execute(select(table).where(
                table.c.user_id == user_id, table.c.request_key == key,
            ))).mappings().one_or_none()
            if previous is not None:
                if (previous.seed_id != seed_id or previous.stake != bet.stake
                        or any(previous[name] != value for name, value in parameters.items())):
                    raise ValueError("Game request was already used with different parameters")
                return DiceResult(previous.seed_id, previous.nonce, previous.roll, previous.payout, previous.balance, previous.rules_version)

            now = int(time())
            free_wheel = isinstance(bet, WheelBet) and bet.free
            if free_wheel:
                day = now // 86_400
                claimed = await connection.scalar(select(wheel_bets.c.user_id).where(
                    wheel_bets.c.user_id == user_id, wheel_bets.c.free_day == day,
                ))
                if claimed is not None:
                    return None
                parameters["free_day"] = day

            # Check the maximum payout before drawing so no outcomes are selectively rejected.
            if account.balance < bet.stake or account.balance - bet.stake > MAX_RC - bet.winning_payout:
                return None
            after_stake = await connection.scalar(update(users).where(
                target, users.c.balance >= bet.stake, ~users.c.is_banned,
            ).values(balance=users.c.balance - bet.stake).returning(users.c.balance))
            if after_stake is None:
                return None
            source = await self.fairness.reserve(connection, user_id, seed_id)
            roll = uniform_roll(source, size)
            payout = bet.payout(roll)
            balance = after_stake + payout
            ref = f"{seed_id}:{source.nonce}"
            if bet.stake:
                await Wallet.record(connection, user_id, -bet.stake, f"{game}_bet", after_stake, key, now, game=game, ref_id=ref)
            if payout:
                await connection.execute(update(users).where(target).values(balance=balance))
                reward_type = "wheel_free" if free_wheel else f"{game}_payout"
                await Wallet.record(connection, user_id, payout, reward_type, balance, key, now, game=game, ref_id=ref)
            await connection.execute(insert(table).values(
                user_id=user_id, request_key=key, seed_id=seed_id, nonce=source.nonce, stake=bet.stake,
                roll=roll, payout=payout, balance=balance, rules_version=RULES_VERSION, **parameters,
            ))
            await self.fairness.finish(connection, user_id, seed_id, source.nonce)
            return DiceResult(seed_id, source.nonce, roll, payout, balance, RULES_VERSION)
