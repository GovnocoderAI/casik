"""Compute cross-platform standings from the wallet and ledger."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.schema import transactions, users


@dataclass(frozen=True)
class Standing:
    rank: int
    name: str
    score_rc: str
    is_you: bool


class Leaderboards:
    def __init__(self, database: AsyncEngine) -> None:
        self.database = database

    async def standings(self, category: str, viewer: int, limit: int = 10) -> list[Standing]:
        if category not in {"balance", "weekly"} or not 1 <= limit <= 100:
            raise ValueError("Unknown leaderboard or invalid limit")
        base = select(users.c.telegram_id, users.c.first_name).where(~users.c.is_banned)
        if category == "weekly":
            today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
            start = today - timedelta(days=today.weekday())
            filters = (
                transactions.c.created_at >= int(start.timestamp()),
                transactions.c.created_at < int((start + timedelta(days=7)).timestamp()),
                transactions.c.game.is_not(None),
                transactions.c.type.in_(("dice_bet", "dice_payout", "roulette_bet", "roulette_payout",
                                         "slots_bet", "slots_payout", "plinko_bet", "plinko_payout", "wheel_bet", "wheel_payout")),
            )
            if self.database.dialect.name == "sqlite":
                query = base.join(transactions, transactions.c.user_id == users.c.telegram_id).add_columns(
                    transactions.c.amount,
                ).where(*filters)
                totals_by_player: dict[int, tuple[str, int]] = {}
                async with self.database.connect() as connection, connection.stream(query) as rows:
                    async for player, name, amount in rows:
                        _, current = totals_by_player.get(player, (name, 0))
                        totals_by_player[player] = name, current + amount
                ordered = sorted(totals_by_player.items(), key=lambda item: (-item[1][1], item[0]))
                return [Standing(rank, name, str(score), player == viewer)
                        for rank, (player, (name, score)) in enumerate(ordered, 1) if rank <= limit or player == viewer]
            totals = select(transactions.c.user_id, func.sum(transactions.c.amount).label("score")).where(
                *filters,
            ).group_by(transactions.c.user_id).subquery()
            scores = base.join(totals, totals.c.user_id == users.c.telegram_id).add_columns(totals.c.score).subquery()
        else:
            scores = base.add_columns(users.c.balance.label("score")).subquery()
        ranked = select(*scores.c, func.row_number().over(
            order_by=(scores.c.score.desc(), scores.c.telegram_id),
        ).label("rank")).subquery()
        query = select(ranked).where((ranked.c.rank <= limit) | (ranked.c.telegram_id == viewer)).order_by(ranked.c.rank)
        async with self.database.connect() as connection:
            rows = (await connection.execute(query)).all()
        return [Standing(row.rank, row.first_name, str(row.score), row.telegram_id == viewer) for row in rows]
