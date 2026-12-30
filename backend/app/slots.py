"""Five-reel slots with 20 fixed paylines and integer RC settlement."""

from dataclasses import dataclass

REEL = "AAABBCCDXS"
PAYLINES = (
    "00000", "11111", "22222", "01210", "21012",
    "00122", "22100", "01110", "21112", "10001",
    "12221", "01010", "21212", "10101", "12121",
    "02220", "20002", "00200", "22022", "11011",
)
VALUES = {"A": 9, "B": 17, "C": 27, "D": 45}
MULTIPLIERS = {3: 1, 4: 3, 5: 8}
SCATTER_UNITS = 45


def grid(roll: int) -> tuple[tuple[str, ...], ...]:
    stops = tuple(int(stop) for stop in f"{roll:05d}")
    return tuple(tuple(REEL[(stop + row) % len(REEL)] for stop in stops) for row in range(3))


def line_units(symbols: tuple[str, ...]) -> int:
    target = next((symbol for symbol in symbols if symbol != "X"), "D")
    if target not in VALUES:
        return 0
    count = 0
    for symbol in symbols:
        if symbol not in (target, "X"):
            break
        count += 1
    return VALUES[target] * MULTIPLIERS.get(count, 0)


def payout_units(board: tuple[tuple[str, ...], ...]) -> int:
    lines = sum(line_units(tuple(board[int(row)][column] for column, row in enumerate(line))) for line in PAYLINES)
    scatters = sum(row.count("S") for row in board)
    return lines + (SCATTER_UNITS if scatters >= 3 else 0)


@dataclass(frozen=True)
class SlotsBet:
    stake: int

    def __post_init__(self) -> None:
        if not 100 <= self.stake <= 100_000 or self.stake % 100:
            raise ValueError("Slots stake must be a multiple of 100 RC")

    @property
    def winning_payout(self) -> int:
        return self.stake // 100 * (len(PAYLINES) * max(VALUES.values()) * max(MULTIPLIERS.values()) + SCATTER_UNITS)

    def payout(self, roll: int) -> int:
        return self.stake // 100 * payout_units(grid(roll))
