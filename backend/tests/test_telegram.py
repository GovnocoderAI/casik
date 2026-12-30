import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import GetMe, GetUpdates, SendMessage
from aiogram.types import Chat, Message, Update, User
from aiohttp import web

from backend.app.main import (
    DISCLAIMER,
    INSTANCE_ID,
    Route,
    dispatcher,
    poll,
    run_route,
    run_telegram,
    verify,
    verify_public_url,
    watch,
)
from backend.app.tunnel import parse_tunnelmole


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
    def test_tunnelmole_parser_accepts_only_expected_https_host(self) -> None:
        self.assertEqual(
            parse_tunnelmole(b"https://casik-free.tunnelmole.net is forwarding to localhost:8000\n"),
            "https://casik-free.tunnelmole.net",
        )
        self.assertIsNone(parse_tunnelmole(b"https://casik-free.tunnelmole.net.example.org\n"))
        self.assertIsNone(parse_tunnelmole(b"http://casik-free.tunnelmole.net\n"))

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
                date=datetime.now(UTC),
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

    async def test_player_commands_use_saved_language_and_block_banned_users(self) -> None:
        transport = FakeSession()
        bot = Bot("123:test_token", session=transport)
        wallet = SimpleNamespace(access=AsyncMock(side_effect=[(False, "en"), (True, "en")]), balance=AsyncMock(return_value=10_000))
        dp = dispatcher(SimpleNamespace(wallet=wallet, fairness=None, dice=None, leaderboards=None))
        for update_id in (1, 2):
            await dp.feed_update(bot, Update(
                update_id=update_id,
                message=Message(
                    message_id=update_id, chat=Chat(id=7, type="private"),
                    from_user=User(id=7, is_bot=False, first_name="Player", language_code="ru"),
                    date=datetime.now(UTC), text="/balance",
                ),
            ))
        self.assertEqual([message.text for message in transport.messages], [
            "Balance: 10,000 RC.", "Access to casik is restricted.",
        ])
        wallet.balance.assert_awaited_once_with(7)

    async def test_watchdog_rejects_three_consecutive_failures(self) -> None:
        bot = Bot("123:test_token", session=FakeSession())
        probe = AsyncMock(side_effect=[TimeoutError, None, TimeoutError, TimeoutError, TimeoutError])
        with (
            patch("backend.app.main.verify", probe),
            patch("backend.app.main.wait_or_stop"),
            self.assertRaises(TimeoutError),
        ):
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

        async def run(bot, shutdown, wallet):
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

    async def test_unreachable_public_url_falls_back_to_verified_tunnel(self) -> None:
        primary = "https://app.example.test"
        tunnel_url = "https://backup.trycloudflare.com"
        stop = asyncio.Event()

        @asynccontextmanager
        async def tunnel(port):
            self.assertEqual(port, 8000)
            yield tunnel_url

        polling = AsyncMock()
        probe = AsyncMock(side_effect=[False, False, False, True])
        with (
            patch.dict("os.environ", {"TUNNEL_PROVIDER": "auto"}),
            patch("backend.app.main.quick_tunnel", tunnel),
            patch("backend.app.main.poll", polling),
            patch("backend.app.main.verify_public_url", probe),
            patch("backend.app.main.wait_or_stop"),
        ):
            await run_telegram("123:test_token", primary, 8000, stop)
        polling.assert_awaited_once_with("123:test_token", tunnel_url, stop, None)

    async def test_auto_releases_rejected_provider_before_next_attempt(self) -> None:
        stop = asyncio.Event()
        first = "https://first.trycloudflare.com"
        second = "https://second.example.test"
        events = []

        @asynccontextmanager
        async def provider(url):
            events.append(("open", url))
            try:
                yield url
            finally:
                events.append(("close", url))

        polling = AsyncMock()
        with (
            patch.dict("os.environ", {"TUNNEL_PROVIDER": "auto"}),
            patch("backend.app.main.quick_tunnel", lambda _: provider(first)),
            patch("backend.app.main.ngrok_tunnel", lambda _: provider(second)),
            patch("backend.app.main.poll", polling),
            patch("backend.app.main.verify_public_url", AsyncMock(side_effect=[False, False, False, True])),
            patch("backend.app.main.wait_or_stop"),
        ):
            await run_telegram("123:test_token", None, 8000, stop)
        self.assertEqual(events, [("open", first), ("close", first), ("open", second), ("close", second)])
        polling.assert_awaited_once_with("123:test_token", second, stop, None)

    async def test_public_check_rejects_warning_page_even_when_health_passes(self) -> None:
        app = web.Application()
        page = "<h1>Provider warning</h1>"

        async def health(request):
            return web.json_response({"instance_id": INSTANCE_ID})

        async def index(request):
            self.assertIn("Android", request.headers["User-Agent"])
            return web.Response(text=page, content_type="text/html")

        app.router.add_get("/health", health)
        app.router.add_get("/", index)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            port = runner.addresses[0][1]
            url = f"http://127.0.0.1:{port}"
            with patch.dict("os.environ", {"CASIK_INSTANCE_ID": INSTANCE_ID}):
                self.assertFalse(await verify_public_url(url))
                page = '<body data-app="casik">'
                self.assertTrue(await verify_public_url(url))
        finally:
            await runner.cleanup()
