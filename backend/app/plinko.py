"""Versioned Plinko paths and payout tables."""

from dataclasses import dataclass
from functools import cache
from math import comb

RISK_POWER = {"low": 1, "medium": 2, "high": 4}
PAYOUT_SCALE = 10_000


@cache
def multipliers(rows: int, risk: str) -> tuple[int, ...]:
    weights = tuple(1 + abs(2 * pocket - rows) ** RISK_POWER[risk] for pocket in range(rows + 1))
    total = sum(comb(rows, pocket) * weight for pocket, weight in enumerate(weights))
    return tuple(9700 * (1 << rows) * weight // total for weight in weights)


def path(roll: int, rows: int) -> str:
    return "".join("R" if bit == "1" else "L" for bit in f"{roll:0{rows}b}")


@dataclass(frozen=True)
class PlinkoBet:
    stake: int
    rows: int
    risk: str

    def __post_init__(self) -> None:
        if not 100 <= self.stake <= 100_000 or not 8 <= self.rows <= 16 or self.risk not in RISK_POWER:
            raise ValueError("Invalid Plinko bet")

    @property
    def winning_payout(self) -> int:
        return self.stake * multipliers(self.rows, self.risk)[0] // PAYOUT_SCALE

    def payout(self, roll: int) -> int:
        return self.stake * multipliers(self.rows, self.risk)[roll.bit_count()] // PAYOUT_SCALE
