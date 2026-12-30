"""Storage lifecycle shared by Lite and Full."""

import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.database import open_database
from backend.app.dice import Dice
from backend.app.fairness_store import Fairness
from backend.app.leaderboards import Leaderboards
from backend.app.wallet import Wallet

STORAGE_ERRORS = (SQLAlchemyError, RedisError, OSError, TimeoutError)


class Storage:
    def __init__(self, database: AsyncEngine, cache: Redis | None) -> None:
        self.database = database
        self.cache = cache
        self.wallet = Wallet(database)
        self.fairness = Fairness(database)
        self.dice = Dice(database, self.fairness)
        self.leaderboards = Leaderboards(database)

    async def ready(self) -> None:
        async with self.database.connect() as connection:
            await connection.execute(text("SELECT 1"))
        if self.cache is not None:
            await self.cache.ping()


@asynccontextmanager
async def open_storage(root: Path) -> AsyncIterator[Storage]:
    mode = os.environ.get("CASIK_MODE", "lite")
    if mode not in ("lite", "full"):
        raise ValueError("CASIK_MODE must be lite or full")
    async with AsyncExitStack() as stack:
        cache = None
        if mode == "full":
            if not (redis_url := os.environ.get("REDIS_URL")):
                raise ValueError("Full requires REDIS_URL")
            cache = Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
            stack.push_async_callback(cache.aclose)
        database = await stack.enter_async_context(open_database(root))
        storage = Storage(database, cache)
        await storage.ready()
        yield storage
