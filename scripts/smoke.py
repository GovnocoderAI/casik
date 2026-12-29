"""Check the normal launch entry point without contacting Telegram."""

import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    windows = os.name == "nt"
    command = ["cmd.exe", "/d", "/c", "run.bat"] if windows else ["./run.sh"]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "CASIK_PORT": str(port), "SKIP_TELEGRAM_CHECK": "1"}
    with subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if windows else 0,
        start_new_session=not windows,
    ) as process:
        try:
            deadline = time.monotonic() + 30
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f"casik stopped with code {process.returncode}")
                try:
                    with urlopen(base + "/health", timeout=1) as response:
                        health = json.load(response)
                        assert health["status"] == "ok" and health["service"] == "casik"
                        assert len(health["instance_id"]) == 32
                except URLError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.2)
                else:
                    break
            with urlopen(base + "/", timeout=2) as response:
                assert b"<h1>casik</h1>" in response.read()
            with urlopen(base + "/static/app.css", timeout=2) as response:
                assert response.headers.get_content_type() == "text/css"
            print("casik smoke: /health, / and /static/app.css passed", flush=True)
        finally:
            if process.poll() is None:
                if windows:
                    subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                        check=True,
                        capture_output=True,
                    )
                else:
                    os.killpg(process.pid, signal.SIGTERM)
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
