"""European single-zero roulette, with integer RC payouts."""

from dataclasses import dataclass

RED = frozenset({1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36})
OUTSIDE = frozenset({"red", "black", "odd", "even", "low", "high"})
POCKETS = frozenset(str(pocket) for pocket in range(37))


@dataclass(frozen=True)
class RouletteBet:
    stake: int
    choice: str

    def __post_init__(self) -> None:
        if not 100 <= self.stake <= 100_000 or self.choice not in OUTSIDE | POCKETS:
            raise ValueError("Invalid roulette bet")

    @property
    def winning_payout(self) -> int:
        return self.stake * (2 if self.choice in OUTSIDE else 36)

    def payout(self, roll: int) -> int:
        if self.choice not in OUTSIDE:
            return self.winning_payout if roll == int(self.choice) else 0
        if not roll:
            return 0
        winning_choices = {
            "red" if roll in RED else "black",
            "odd" if roll % 2 else "even",
            "low" if roll <= 18 else "high",
        }
        return self.winning_payout if self.choice in winning_choices else 0
