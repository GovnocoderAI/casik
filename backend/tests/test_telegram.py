import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import GetMe, GetUpdates, SendMessage
from aiogram.types import Chat, Message, Update, User

from backend.app.main import DISCLAIMER, Route, dispatcher, poll, run_route, verify, watch


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[SendMessage] = []
        self.polling = asyncio.Event()

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return User(id=123, is_bot=True, first_name="casik")
        if isinstance(method, SendMessage):
            self.messages.append(method)
            return True
        if isinstance(method, GetUpdates):
            self.polling.set()
            await asyncio.Future()
        raise AssertionError(type(method).__name__)

    async def close(self) -> None:
        pass

    async def stream_content(self, *args, **kwargs):
        for chunk in ():
            yield chunk


class TelegramTests(IsolatedAsyncioTestCase):
    async def test_start_reply(self) -> None:
        transport = FakeSession()
        bot = Bot("123:test_token", session=transport)
        self.assertEqual((await verify(bot)).id, 123)
        update = Update(
            update_id=1,
            message=Message(
                message_id=1,
                chat=Chat(id=7, type="private"),
                from_user=User(id=7, is_bot=False, first_name="Player"),
                date=datetime.now(timezone.utc),
                text="/start",
            ),
        )
        await dispatcher().feed_update(bot, update)
        self.assertEqual(len(transport.messages), 1)
        self.assertIn(DISCLAIMER, transport.messages[0].text)

    async def test_polling_stops_on_shutdown(self) -> None:
        transport = FakeSession()
        bot = Bot("123:test_token", session=transport)
        stop = asyncio.Event()
        running = asyncio.create_task(run_route(bot, stop))
        try:
            await asyncio.wait_for(transport.polling.wait(), 2)
        finally:
            stop.set()
            await asyncio.wait_for(running, 2)

    async def test_watchdog_rejects_three_consecutive_failures(self) -> None:
        bot = Bot("123:test_token", session=FakeSession())
        probe = AsyncMock(side_effect=[TimeoutError, None, TimeoutError, TimeoutError, TimeoutError])
        with patch("backend.app.main.verify", probe), patch("backend.app.main.wait_or_stop"):
            with self.assertRaises(TimeoutError):
                await watch(bot, asyncio.Event())
        self.assertEqual(probe.await_count, 5)

    async def test_poll_switches_routes_without_overlapping_sessions(self) -> None:
        stop = asyncio.Event()
        visits = []
        active = None

        @asynccontextmanager
        async def open_route(token, route):
            nonlocal active
            self.assertIsNone(active)
            active = route.name
            visits.append(route.name)
            try:
                yield Bot(token, session=FakeSession())
            finally:
                active = None

        async def run(bot, shutdown):
            if active == "direct":
                raise TimeoutError
            shutdown.set()

        with (
            patch("backend.app.main.routes", AsyncMock(return_value=[Route("direct"), Route("user_proxy")])),
            patch("backend.app.main.session", open_route),
            patch("backend.app.main.configure_menu", AsyncMock()),
            patch("backend.app.main.run_route", run),
        ):
            await asyncio.wait_for(poll("123:test_token", None, stop), 2)
        self.assertEqual(visits, ["direct", "user_proxy"])
        self.assertIsNone(active)
