"""Manage a local cloudflared quick tunnel for the Mini App."""

import asyncio
from contextlib import asynccontextmanager
import logging
import re
import shutil


logger = logging.getLogger("casik")
QUICK_URL = re.compile(rb"https://[a-z0-9-]+\.trycloudflare\.com\b")


async def capture_url(process: asyncio.subprocess.Process, found: asyncio.Future[str]) -> None:
    assert process.stdout is not None
    while line := await process.stdout.readline():
        if not found.done() and (match := QUICK_URL.search(line)):
            found.set_result(match.group().decode("ascii"))
    if not found.done():
        found.cancel()


@asynccontextmanager
async def quick_tunnel(port: int):
    executable = shutil.which("cloudflared")
    if executable is None:
        logger.warning("cloudflared не найден. Укажите PUBLIC_URL или установите cloudflared.")
        yield None
        return
    try:
        process = await asyncio.create_subprocess_exec(
            executable, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
    except OSError:
        logger.warning("Не удалось запустить cloudflared.")
        yield None
        return
    found = asyncio.get_running_loop().create_future()
    output = asyncio.create_task(capture_url(process, found))
    try:
        done, _ = await asyncio.wait((found,), timeout=25)
        url = found.result() if done and not found.cancelled() else None
        if url is None:
            logger.warning("cloudflared не выдал HTTPS-адрес.")
        else:
            logger.info("Mini App: %s", url)
        yield url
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
        await asyncio.gather(output, return_exceptions=True)
