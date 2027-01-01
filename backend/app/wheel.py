"""Ten equally likely prize sectors for free and paid spins."""

from dataclasses import dataclass

WHEEL_PRICE = 100
FREE_PRIZES = (0, 5, 10, 15, 20, 25, 30, 40, 50, 100)
PAID_PRIZES = (0, 0, 20, 40, 60, 70, 100, 130, 200, 350)


@dataclass(frozen=True)
class WheelBet:
    free: bool

    @property
    def stake(self) -> int:
        return 0 if self.free else WHEEL_PRICE

    @property
    def prizes(self) -> tuple[int, ...]:
        return FREE_PRIZES if self.free else PAID_PRIZES

    @property
    def winning_payout(self) -> int:
        return max(self.prizes)

    def payout(self, roll: int) -> int:
        return self.prizes[roll]
