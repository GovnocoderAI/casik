"""Open the transactional database and serialize startup migrations."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, event, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

MIGRATION_LOCK = 410_233_119


@asynccontextmanager
async def write_transaction(engine: AsyncEngine):
    async with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            await connection.exec_driver_sql("BEGIN IMMEDIATE")
        yield connection


def upgrade(connection: Connection) -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


@asynccontextmanager
async def open_database(root: Path) -> AsyncIterator[AsyncEngine]:
    if os.environ.get("CASIK_MODE", "lite") == "full":
        if not (raw_url := os.environ.get("DATABASE_URL")):
            raise ValueError("Full requires DATABASE_URL")
        engine = create_async_engine(make_url(raw_url).set(drivername="postgresql+asyncpg"))
    else:
        directory = root / "data"
        directory.mkdir(parents=True, exist_ok=True)
        engine = create_async_engine(URL.create("sqlite+aiosqlite", database=str(directory / "casik.sqlite3")))

        @event.listens_for(engine.sync_engine, "connect")
        def sqlite_settings(connection, _record) -> None:
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA busy_timeout=15000")
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    try:
        async with engine.begin() as connection:
            if engine.dialect.name == "sqlite":
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                await connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK})
            await connection.run_sync(upgrade)
        yield engine
    finally:
        await engine.dispose()
