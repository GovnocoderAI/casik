"""Run the Lite web application and optional Telegram polling together."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass

from aiogram import Bot, Dispatcher, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramUnauthorizedError
from aiogram.filters import CommandStart
from aiogram.types import BotCommand, MenuButtonWebApp, Message, User, WebAppInfo
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from python_socks import ProxyConnectionError, ProxyError, ProxyTimeoutError
import uvicorn


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "frontend" / "public"
DISCLAIMER = (
    "Это симулятор. RC — виртуальные очки без денежной ценности. "
    "Проект создан для развлечения и изучения механик."
)
logger = logging.getLogger("casik")
LOCAL_PROXIES = (
    "socks5://127.0.0.1:10808", "http://127.0.0.1:10809", "http://127.0.0.1:7890",
    "socks5://127.0.0.1:2080", "http://127.0.0.1:12334", "socks5://127.0.0.1:40000",
    "socks5://127.0.0.1:9050", "socks5://127.0.0.1:9150",
)
NETWORK_ERRORS = (
    TelegramNetworkError, TimeoutError, OSError, ProxyError, ProxyConnectionError, ProxyTimeoutError,
)
ROUTE_ERRORS = (*NETWORK_ERRORS, TelegramAPIError, ValueError)


@dataclass(frozen=True)
class Route:
    name: str
    proxy: str | None = field(default=None, repr=False)


async def local_route(address: str) -> Route | None:
    port = urlsplit(address).port
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 0.3)
        writer.close()
        await writer.wait_closed()
    except (OSError, TimeoutError):
        return None
    return Route(f"local_proxy:{port}", address)


async def routes() -> list[Route]:
    result = [Route("direct")]
    if not proxy_bypass("api.telegram.org"):
        proxies = getproxies()
        proxy = proxies.get("https") or proxies.get("all")
        if proxy:
            result.append(Route("env_proxy", proxy))
    detected = await asyncio.gather(*(local_route(address) for address in LOCAL_PROXIES))
    result.extend(route for route in detected if route is not None)
    if proxy := os.environ.get("TG_PROXY"):
        result.append(Route("user_proxy", proxy))
    return result


def proxy_address(proxy: str | None) -> str | None:
    if proxy is None:
        return None
    # aiohttp-socks resolves SOCKS5 destinations remotely by default.
    if proxy.startswith("socks5h://"):
        return proxy.replace("socks5h://", "socks5://", 1)
    if "://" not in proxy:
        return "http://" + proxy
    return proxy


@asynccontextmanager
async def session(token: str, route: Route):
    transport = AiohttpSession(proxy=proxy_address(route.proxy), timeout=30)
    async with transport:
        yield Bot(token=token, session=transport)


def public_url() -> str | None:
    if not (value := os.environ.get("PUBLIC_URL")):
        return None
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("PUBLIC_URL должен быть HTTPS-адресом без учётных данных.")
    return value


async def verify(bot: Bot) -> User:
    return await asyncio.wait_for(bot.get_me(), timeout=6)


async def doctor(token: str) -> int:
    if not token:
        logger.error("Укажите BOT_TOKEN в локальном .env.")
        return 1
    working = False
    for route in await routes():
        started = asyncio.get_running_loop().time()
        try:
            async with session(token, route) as bot:
                user = await verify(bot)
        except TelegramUnauthorizedError:
            logger.error("Telegram отклонил BOT_TOKEN.")
            return 1
        except ROUTE_ERRORS as error:
            logger.info("%s: недоступен (%s)", route.name, type(error).__name__)
        else:
            elapsed = asyncio.get_running_loop().time() - started
            logger.info("%s: работает, %.2f с (@%s)", route.name, elapsed, user.username)
            working = True
    return 0 if working else 1


def dispatcher() -> Dispatcher:
    router = Router()

    @router.message(CommandStart())
    async def start(message: Message) -> None:
        await message.answer(f"Добро пожаловать в casik!\n\n{DISCLAIMER}")

    result = Dispatcher()
    result.include_router(router)
    return result


async def wait_or_stop(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def watch(bot: Bot, stop: asyncio.Event) -> None:
    failures = 0
    while not stop.is_set():
        await wait_or_stop(stop, 15)
        if stop.is_set():
            return
        try:
            await verify(bot)
        except TelegramUnauthorizedError:
            raise
        except NETWORK_ERRORS:
            failures += 1
            if failures >= 3:
                raise TimeoutError("Telegram route no longer responds") from None
        except TelegramAPIError:
            failures = 0
        else:
            failures = 0


async def run_route(bot: Bot, stop: asyncio.Event) -> None:
    dp = dispatcher()
    polling = asyncio.create_task(dp.start_polling(
        bot, handle_signals=False, close_bot_session=False, handle_as_tasks=False
    ))
    watchdog = asyncio.create_task(watch(bot, stop))
    try:
        done, _ = await asyncio.wait((polling, watchdog), return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        if not polling.done():
            await dp.stop_polling()
        watchdog.cancel()
        await asyncio.gather(polling, watchdog, return_exceptions=True)


async def configure_menu(bot: Bot, url: str | None) -> None:
    await bot.set_my_commands([BotCommand(command="start", description="Открыть casik")])
    if url:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Открыть casik", web_app=WebAppInfo(url=url))
        )


async def poll(token: str, url: str | None, stop: asyncio.Event) -> None:
    while not stop.is_set():
        for route in await routes():
            if stop.is_set():
                return
            try:
                async with session(token, route) as bot:
                    user = await verify(bot)
                    if stop.is_set():
                        return
                    try:
                        await asyncio.wait_for(configure_menu(bot, url), timeout=6)
                    except TelegramUnauthorizedError:
                        raise
                    except ROUTE_ERRORS as error:
                        logger.warning(
                            "Не удалось обновить меню Telegram (%s)", type(error).__name__
                        )
                    if stop.is_set():
                        return
                    logger.info("Бот @%s подключён: %s", user.username, route.name)
                    await run_route(bot, stop)
            except TelegramUnauthorizedError:
                logger.error("Telegram отклонил BOT_TOKEN.")
                return
            except ROUTE_ERRORS as error:
                logger.warning("%s: подключение не удалось (%s)", route.name, type(error).__name__)
        if not stop.is_set():
            logger.warning("Нет доступного маршрута. Проверьте VPN или TG_PROXY.")
            await wait_or_stop(stop, 15)


def create_app(token: str = "", url: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        stop = asyncio.Event()
        task = asyncio.create_task(poll(token, url, stop)) if token else None
        try:
            yield
        finally:
            if task is not None:
                stop.set()
                await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "casik"}

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(WEB / "index.html")

    return app


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("start", "doctor"))
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", interpolate=False)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # Third-party exceptions can include Bot API URLs or proxy credentials.
    for name in ("aiogram", "aiohttp", "aiohttp_socks"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    token = os.environ.get("BOT_TOKEN", "")
    if args.command == "doctor":
        return asyncio.run(doctor(token))
    try:
        url = public_url()
        port = int(os.environ.get("CASIK_PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        logger.error("Проверьте PUBLIC_URL (HTTPS) и CASIK_PORT (1–65535).")
        return 1
    if os.environ.get("SKIP_TELEGRAM_CHECK") == "1":
        token = ""
    if not token:
        logger.info("Локальный запуск без Telegram.")
    uvicorn.run(create_app(token, url), host="127.0.0.1", port=port, access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
