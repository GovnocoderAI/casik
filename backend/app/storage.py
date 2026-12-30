"""Storage lifecycle for the Lite and Full launch modes."""

import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Protocol

import aiosqlite
import asyncpg
from redis.asyncio import Redis
from redis.exceptions import RedisError

STORAGE_ERRORS = (aiosqlite.Error, asyncpg.PostgresError, RedisError, OSError, TimeoutError)


class Storage(Protocol):
    async def ready(self) -> None: ...


class LiteStorage:
    def __init__(self, database: aiosqlite.Connection) -> None:
        self.database = database

    async def ready(self) -> None:
        async with self.database.execute("SELECT 1") as cursor:
            await cursor.fetchone()


class FullStorage:
    def __init__(self, database: asyncpg.Pool, cache: Redis) -> None:
        self.database = database
        self.cache = cache

    async def ready(self) -> None:
        await self.database.fetchval("SELECT 1", timeout=2)
        await self.cache.ping()


@asynccontextmanager
async def open_storage(root: Path) -> AsyncIterator[Storage]:
    mode = os.environ.get("CASIK_MODE", "lite")
    if mode not in ("lite", "full"):
        raise ValueError("CASIK_MODE must be lite or full")
    async with AsyncExitStack() as stack:
        storage: Storage
        if mode == "lite":
            directory = root / "data"
            directory.mkdir(parents=True, exist_ok=True)
            database = await stack.enter_async_context(aiosqlite.connect(directory / "casik.sqlite3"))
            async with database.execute("PRAGMA journal_mode=WAL") as cursor:
                await cursor.fetchone()
            async with database.execute("PRAGMA foreign_keys=ON"):
                pass
            storage = LiteStorage(database)
        else:
            database_url = os.environ.get("DATABASE_URL")
            redis_url = os.environ.get("REDIS_URL")
            if not database_url or not redis_url:
                raise ValueError("Full requires DATABASE_URL and REDIS_URL")
            pool = await stack.enter_async_context(
                asyncpg.create_pool(database_url, min_size=1, max_size=5, timeout=5)
            )
            cache = Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
            stack.push_async_callback(cache.aclose)
            storage = FullStorage(pool, cache)
        await storage.ready()
        yield storage
