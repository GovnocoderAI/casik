"""Manage HTTPS tunnels for the Mini App."""

import asyncio
import json
import logging
import os
import re
import shutil
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

logger = logging.getLogger("casik")
QUICK_URL = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com\b")
TUNNELMOLE_URL = re.compile(rb"https://[a-z0-9-]+\.tunnelmole\.net(?=[/\s]|$)")


def parse_cloudflared(line: bytes) -> str | None:
    match = QUICK_URL.search(line)
    return match.group().decode("ascii") if match else None


def parse_tunnelmole(line: bytes) -> str | None:
    match = TUNNELMOLE_URL.search(line)
    return match.group().decode("ascii") if match else None


def parse_ngrok(line: bytes) -> str | None:
    try:
        record = json.loads(line)
        if not isinstance(record, dict) or record.get("msg") != "started tunnel":
            return None
        url = record.get("url")
        if isinstance(url, str) and urlsplit(url).scheme == "https":
            return url
    except (ValueError, UnicodeError):
        pass
    return None


async def capture_url(process, found, parse_url) -> None:
    assert process.stdout is not None
    while line := await process.stdout.readline():
        if not found.done() and (url := parse_url(line)):
            found.set_result(url)
    if not found.done():
        found.cancel()


@asynccontextmanager
async def tunnel_process(provider: str, args: list[str], parse_url, *, settings: dict[str, str] | None = None):
    executable = shutil.which(provider)
    if executable is None:
        logger.info("%s не найден в PATH.", provider)
        yield None
        return
    # Tunnel clients need system and provider settings, never casik credentials.
    excluded = {"BOT_TOKEN", "DATABASE_URL", "REDIS_URL", "TG_PROXY", "TG_API_BASE", "CASIK_SESSION_SECRET"}
    env = {key: value for key, value in os.environ.items() if key.upper() not in excluded}
    env.update(settings or {})
    try:
        process = await asyncio.create_subprocess_exec(
            executable, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=env,
        )
    except OSError:
        logger.warning("Не удалось запустить %s.", provider)
        yield None
        return
    found = asyncio.get_running_loop().create_future()
    output = asyncio.create_task(capture_url(process, found, parse_url))
    try:
        done, _ = await asyncio.wait((found,), timeout=25)
        url = found.result() if done and not found.cancelled() else None
        if url is None:
            logger.warning("%s не выдал HTTPS-адрес.", provider)
        else:
            logger.info("Mini App: %s", url)
        yield url
    finally:
        if os.name == "nt" and provider.endswith(".cmd") and process.returncode is None:
            cleanup = await asyncio.create_subprocess_exec(
                "taskkill.exe", "/PID", str(process.pid), "/T", "/F",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            await cleanup.wait()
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
        await asyncio.gather(output, return_exceptions=True)


def quick_tunnel(port: int):
    return tunnel_process(
        "cloudflared", ["tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        parse_cloudflared,
    )


def ngrok_tunnel(port: int):
    return tunnel_process(
        "ngrok", ["http", f"http://127.0.0.1:{port}", "--log=stdout", "--log-format=json"],
        parse_ngrok,
    )


def tunnelmole_tunnel(port: int):
    provider = "tmole.cmd" if os.name == "nt" else "tmole"
    args = [str(port)]
    if not shutil.which(provider):
        provider = "npx.cmd" if os.name == "nt" else "npx"
        args = ["--yes", "--package=tunnelmole@2.4.4", "tmole", str(port)]
    return tunnel_process(provider, args, parse_tunnelmole, settings={"TUNNELMOLE_TELEMETRY": "0"})
