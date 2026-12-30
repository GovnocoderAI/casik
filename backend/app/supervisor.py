"""Foreground process supervisor for a Full installation."""

import logging
import os
import signal
import subprocess
import sys
from threading import Event
from time import monotonic
from uuid import uuid4

logger = logging.getLogger("casik")
ROLES = ("api", "worker", "bot")


def run_full() -> int:
    stop = Event()
    signals = (signal.SIGINT, signal.SIGTERM)
    if os.name == "nt":
        signals += (signal.SIGBREAK,)
    for sig in signals:
        signal.signal(sig, lambda *_: stop.set())
    env = {**os.environ, "CASIK_INSTANCE_ID": uuid4().hex}
    children = {}
    retry_at = dict.fromkeys(ROLES, 0.0)
    delays = dict.fromkeys(ROLES, 1)
    try:
        while not stop.is_set():
            now = monotonic()
            for role in ROLES:
                if role in children:
                    child, started = children[role]
                    if child.poll() is None:
                        continue
                    logger.warning("%s завершился, код %s.", role, child.returncode)
                    if now - started > 30:
                        delays[role] = 1
                    retry_at[role] = now + delays[role]
                    delays[role] = min(30, delays[role] * 2)
                    del children[role]
                if now >= retry_at[role]:
                    child = subprocess.Popen(
                        [sys.executable, "-m", "backend.app.main", role], env=env,
                        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
                    )
                    children[role] = child, now
                    logger.info("%s запущен: PID %s.", role, child.pid)
            stop.wait(0.25)
    finally:
        live = [child for child, _ in children.values() if child.poll() is None]
        for child in live:
            try:
                if os.name == "nt":
                    child.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    child.terminate()
            except OSError:
                pass
        deadline = monotonic() + 20
        for child in live:
            try:
                child.wait(timeout=max(0, deadline - monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
    return 0
