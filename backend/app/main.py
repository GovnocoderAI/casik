"""Run the Lite web application and optional Telegram polling together."""

import argparse
import asyncio
import logging
import os
import shutil
import signal
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass
from uuid import uuid4

import uvicorn
from aiogram import Bot, Dispatcher, Router
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramNetworkError,
    TelegramUnauthorizedError,
)
from aiogram.filters import Command, CommandStart
from aiogram.types import BotCommand, MenuButtonWebApp, Message, User, WebAppInfo
from aiohttp import ClientError, ClientSession, ClientTimeout
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from python_socks import ProxyConnectionError, ProxyError, ProxyTimeoutError

from backend.app.bot_locale import DISCLAIMER_EN, DISCLAIMER_RU, PlayerAccess, text
from backend.app.dice_bot import dice_router
from backend.app.fairness_api import router as fairness_api
from backend.app.fairness_bot import fairness_router
from backend.app.miniapp import router as miniapp_api
from backend.app.player_bot import player_router
from backend.app.storage import STORAGE_ERRORS, Storage, open_storage
from backend.app.supervisor import run_full
from backend.app.tunnel import ngrok_tunnel, quick_tunnel, tunnelmole_tunnel

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "frontend" / "public"
DISCLAIMER = DISCLAIMER_RU
logger = logging.getLogger("casik")
INSTANCE_ID = uuid4().hex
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
    api_base: str | None = field(default=None, repr=False)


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
    candidates = {"direct": [Route("direct")]}
    if not proxy_bypass("api.telegram.org"):
        proxies = getproxies()
        proxy = proxies.get("https") or proxies.get("all")
        if proxy:
            candidates["env_proxy"] = [Route("env_proxy", proxy)]
    detected = await asyncio.gather(*(local_route(address) for address in LOCAL_PROXIES))
    candidates["local_proxy_autodetect"] = [route for route in detected if route is not None]
    if proxy := os.environ.get("TG_PROXY"):
        candidates["user_proxy"] = [Route("user_proxy", proxy)]
    if base := os.environ.get("TG_API_BASE"):
        try:
            candidates["custom_api_base"] = [Route("custom_api_base", api_base=https_url(base))]
        except ValueError:
            logger.warning("TG_API_BASE должен быть HTTPS-адресом без учётных данных.")
    if proxy := core_proxy():
        candidates["bundled_core"] = [Route("bundled_core", proxy)]
    default_order = "direct,env_proxy,local_proxy_autodetect,user_proxy,bundled_core,custom_api_base"
    names = dict.fromkeys(name.strip() for name in os.environ.get("TG_ROUTES", default_order).split(","))
    return [route for name in names for route in candidates.get(name, ())]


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
    if route.api_base:
        transport.api = TelegramAPIServer.from_base(route.api_base)
    async with transport:
        yield Bot(token=token, session=transport)


def https_url(value: str) -> str:
    parts = urlsplit(value)
    if (parts.scheme != "https" or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment):
        raise ValueError("Expected an HTTPS URL without user information, query or fragment")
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
    if not working:
        logger.error("Нет доступного маршрута. Включите VPN, задайте TG_PROXY или свой TG_API_BASE.")
    return 0 if working else 1


def dispatcher(storage: Storage | None = None) -> Dispatcher:
    router = Router()
    wallet = storage.wallet if storage is not None else None

    @router.message(CommandStart())
    async def start(message: Message, language: str = "ru") -> None:
        if wallet is not None and message.from_user is not None:
            user = message.from_user
            await wallet.register(user.id, user.first_name, user.username)
        await message.answer(text(
            language, f"Добро пожаловать в casik!\n\n{DISCLAIMER}", f"Welcome to casik!\n\n{DISCLAIMER_EN}",
        ))

    @router.message(Command("help"))
    async def help_command(message: Message, language: str = "ru") -> None:
        await message.answer(text(
            language,
            "/start — регистрация\n/balance — баланс\n/profile — профиль\n/daily — награда дня\n"
            "/rescue — спасательный круг\n/dice — игра Dice\n/roulette — рулетка\n/slots — слоты\n"
            "/plinko — Plinko\n/wheel — колесо фортуны\n/top — рейтинг\n"
            "/fair — честность\n/verify — проверка\n/settings — язык",
            "/start — register\n/balance — balance\n/profile — profile\n/daily — daily reward\n"
            "/rescue — recovery reward\n/dice — play Dice\n/roulette — roulette\n/slots — slots\n"
            "/plinko — Plinko\n/wheel — prize wheel\n/top — leaderboard\n"
            "/fair — fairness\n/verify — verify a draw\n/settings — language",
        ))

    if wallet is not None:
        @router.message(Command("balance"))
        async def balance(message: Message, language: str = "ru") -> None:
            if message.from_user is None or message.chat.type != "private":
                return
            amount = await wallet.balance(message.from_user.id)
            if amount is None:
                await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            else:
                await message.answer(text(language, f"Баланс: {amount:,} RC.", f"Balance: {amount:,} RC."))

    result = Dispatcher()
    result.include_router(router)
    if storage is not None:
        result.message.middleware(PlayerAccess(storage.wallet))
        result.include_router(fairness_router(storage.fairness))
        result.include_router(player_router(storage.wallet, storage.leaderboards))
        result.include_router(dice_router(storage.dice))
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


async def run_route(bot: Bot, stop: asyncio.Event, storage: Storage | None = None) -> None:
    dp = dispatcher(storage)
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
    await bot.set_my_commands([
        BotCommand(command="start", description="Открыть casik"),
        BotCommand(command="help", description="Список команд"),
        BotCommand(command="balance", description="Баланс RC"),
        BotCommand(command="profile", description="Профиль игрока"),
        BotCommand(command="rescue", description="Спасательный круг"),
        BotCommand(command="daily", description="Ежедневная награда"),
        BotCommand(command="dice", description="Игра Dice"),
        BotCommand(command="roulette", description="Европейская рулетка"),
        BotCommand(command="slots", description="Слоты на 20 линий"),
        BotCommand(command="plinko", description="Plinko: 8–16 рядов"),
        BotCommand(command="wheel", description="Колесо фортуны"),
        BotCommand(command="top", description="Лидерборды"),
        BotCommand(command="settings", description="Выбрать язык"),
        BotCommand(command="fair", description="Проверяемая честность"),
        BotCommand(command="verify", description="Проверить раскрытый seed"),
    ])
    if url:
        await bot.set_chat_menu_button(
            menu_button=MenuButtonWebApp(text="Открыть casik", web_app=WebAppInfo(url=url))
        )


async def verify_public_url(url: str) -> bool:
    try:
        async with ClientSession(timeout=ClientTimeout(total=4)) as client:
            async with client.get(url.rstrip("/") + "/health", allow_redirects=False) as response:
                if response.status != 200 or response.content_type != "application/json":
                    return False
                health = await response.json()
            instance_id = os.environ.get("CASIK_INSTANCE_ID") or INSTANCE_ID
            if not isinstance(health, dict) or health.get("instance_id") != instance_id:
                return False
            async with client.get(url.rstrip("/") + "/", allow_redirects=False, headers={
                "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36",
            }) as response:
                if response.status != 200:
                    return False
                page = bytearray()
                async for chunk in response.content.iter_chunked(1024):
                    page.extend(chunk)
                    if b'data-app="casik"' in page:
                        return True
                    if len(page) >= 4096:
                        break
                return False
    except (ClientError, TimeoutError, ValueError):
        return False


async def run_telegram(
    token: str, url: str | None, port: int, stop: asyncio.Event, storage: Storage | None = None,
) -> None:
    async with configured_core():
        await run_published_bot(token, url, port, stop, storage)


async def run_published_bot(
    token: str, url: str | None, port: int, stop: asyncio.Event, storage: Storage | None,
) -> None:
    provider = os.environ.get("TUNNEL_PROVIDER", "off")
    verified = await verified_menu_url(url, stop)
    if verified:
        await poll(token, verified, stop, storage)
        return
    providers = {"cloudflared": quick_tunnel, "ngrok": ngrok_tunnel, "tunnelmole": tunnelmole_tunnel}
    candidates = providers if provider == "auto" else (provider,)
    for name in candidates:
        if stop.is_set():
            return
        if name not in providers:
            continue
        async with providers[name](port) as tunnel_url:
            if verified := await verified_menu_url(tunnel_url, stop):
                await poll(token, verified, stop, storage)
                return
    await poll(token, None, stop, storage)


@asynccontextmanager
async def configured_core():
    config = os.environ.get("TG_CORE_CONFIG")
    if not config:
        yield
        return
    executable = shutil.which("sing-box")
    proxy = core_proxy()
    if not executable or not proxy:
        logger.warning("Для TG_CORE_CONFIG требуются sing-box в PATH и локальный TG_CORE_PROXY.")
        yield
        return
    env = {key: value for key, value in os.environ.items() if key.upper() not in {
        "BOT_TOKEN", "DATABASE_URL", "REDIS_URL", "TG_PROXY", "TG_API_BASE",
    }}
    try:
        process = await asyncio.create_subprocess_exec(
            executable, "run", "-c", config, cwd=ROOT, env=env,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        logger.warning("Не удалось запустить sing-box.")
        yield
        return
    try:
        for _ in range(10):
            if process.returncode is not None:
                logger.warning("sing-box завершился: код %s.", process.returncode)
                break
            if await local_route(proxy):
                break
            await asyncio.sleep(0.2)
        yield
    finally:
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                process.kill()
                await process.wait()


def core_proxy() -> str | None:
    if not (proxy := os.environ.get("TG_CORE_PROXY")):
        return None
    try:
        parts = urlsplit(proxy)
        if parts.scheme in ("socks5", "socks5h") and parts.hostname == "127.0.0.1" and parts.port:
            return proxy
    except ValueError:
        pass
    return None


async def verified_menu_url(url: str | None, stop: asyncio.Event) -> str | None:
    if url:
        for _ in range(3):
            if stop.is_set():
                return None
            if await verify_public_url(url):
                return url
            await wait_or_stop(stop, 1)
        logger.warning("Публичный URL не ведёт на /health этого экземпляра casik.")
    return None


async def poll(token: str, url: str | None, stop: asyncio.Event, storage: Storage | None = None) -> None:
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
                    await run_route(bot, stop, storage)
            except TelegramUnauthorizedError:
                logger.error("Telegram отклонил BOT_TOKEN.")
                return
            except ROUTE_ERRORS as error:
                logger.warning("%s: подключение не удалось (%s)", route.name, type(error).__name__)
        if not stop.is_set():
            logger.warning("Нет доступного маршрута. Проверьте VPN или TG_PROXY.")
            await wait_or_stop(stop, 15)


def create_app(token: str = "", url: str | None = None, port: int = 8000, *, polling: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with open_storage(ROOT) as storage:
            app.state.storage = storage
            stop = asyncio.Event()
            task = asyncio.create_task(run_telegram(token, url, port, stop, storage)) if token and polling else None
            try:
                yield
            finally:
                if task is not None:
                    stop.set()
                    await task

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.bot_token = token
    app.include_router(fairness_api)
    app.include_router(miniapp_api)
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")

    @app.get("/health")
    async def health() -> JSONResponse:
        try:
            await app.state.storage.ready()
        except STORAGE_ERRORS as error:
            logger.warning("Хранилище недоступно (%s)", type(error).__name__)
            return JSONResponse({"status": "unavailable", "service": "casik"}, status_code=503)
        return JSONResponse({
            "status": "ok", "service": "casik",
            "instance_id": os.environ.get("CASIK_INSTANCE_ID") or INSTANCE_ID,
        })

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/verify")
    async def verifier() -> FileResponse:
        return FileResponse(WEB / "verify.html")

    return app


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("start", "api", "bot", "worker", "doctor"))
    parser.add_argument("--if-configured", action="store_true")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env", interpolate=False)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # Third-party exceptions can include Bot API URLs or proxy credentials.
    for name in ("aiogram", "aiohttp", "aiohttp_socks"):
        logging.getLogger(name).setLevel(logging.CRITICAL + 1)
    token = os.environ.get("BOT_TOKEN", "")
    if args.command == "doctor":
        if args.if_configured and not token:
            return 0
        return asyncio.run(run_doctor(token))
    try:
        url = https_url(value) if (value := os.environ.get("PUBLIC_URL")) else None
        port = int(os.environ.get("CASIK_PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        logger.error("Проверьте PUBLIC_URL (HTTPS) и CASIK_PORT (1–65535).")
        return 1
    if os.environ.get("SKIP_TELEGRAM_CHECK") == "1":
        token = ""
    if args.command == "start" and os.environ.get("CASIK_MODE") == "full":
        if not os.environ.get("DATABASE_URL") or not os.environ.get("REDIS_URL"):
            logger.error("Full требует DATABASE_URL и REDIS_URL.")
            return 1
        return run_full()
    if args.command in ("bot", "worker"):
        return asyncio.run(run_service(args.command, token, url, port))
    if not token:
        logger.info("Локальный запуск без Telegram.")
    uvicorn.run(
        create_app(token, url, port, polling=args.command != "api"),
        host=os.environ.get("CASIK_HOST", "127.0.0.1"), port=port, access_log=False,
    )
    return 0


async def run_doctor(token: str) -> int:
    if not token:
        return await doctor(token)
    async with configured_core():
        return await doctor(token)


async def run_service(role: str, token: str, url: str | None, port: int) -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    if os.name != "nt":
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
    else:
        signal.signal(signal.SIGBREAK, lambda *_: loop.call_soon_threadsafe(stop.set))
    try:
        async with open_storage(ROOT) as storage:
            if role == "worker":
                logger.info("Worker: хранилище готово.")
                while not stop.is_set():
                    await wait_or_stop(stop, 15)
                    if not stop.is_set():
                        await storage.ready()
            elif token:
                await run_telegram(token, url, port, stop, storage)
            else:
                logger.info("Бот отключён: BOT_TOKEN не задан или пропущена проверка Telegram.")
                await stop.wait()
    except (*STORAGE_ERRORS, ValueError) as error:
        logger.error("%s завершился (%s).", role, type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
