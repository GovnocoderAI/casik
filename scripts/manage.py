"""Cross-platform entry point for installation and foreground operation."""

import argparse
import getpass
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
SUPPORTED_PYTHON = ((3, 12), (3, 13), (3, 14))


def valid_token(token: str) -> str:
    bot_id, separator, secret = token.partition(":")
    if not separator or not bot_id.isascii() or not bot_id.isdecimal():
        raise ValueError("Неверный формат BOT_TOKEN.")
    if not secret or not secret.isascii() or not all(
        character.isalnum() or character in "_-" for character in secret
    ):
        raise ValueError("Неверный формат BOT_TOKEN.")
    return token


def install(args: argparse.Namespace) -> int:
    if sys.version_info[:2] not in SUPPORTED_PYTHON:
        raise ValueError("Установите Python 3.12–3.14 и повторите запуск.")
    if not PYTHON.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
    print("Установка зависимостей casik…", flush=True)
    subprocess.run(
        [str(PYTHON), "-m", "pip", "install", "-r", "requirements.txt"],
        cwd=ROOT,
        check=True,
    )
    configure(args.non_interactive, no_tunnel=args.no_tunnel, full=args.full)
    if not args.non_interactive and os.environ.get("SKIP_TELEGRAM_CHECK") != "1":
        subprocess.run(
            [str(PYTHON), "-m", "backend.app.main", "doctor", "--if-configured"],
            cwd=ROOT,
            check=False,
        )
    print("Зависимости установлены. Запустите run.bat или ./run.sh.")
    return 0


def configure(non_interactive: bool, *, no_tunnel: bool, full: bool) -> None:
    config = ROOT / ".env"
    if not config.exists():
        token = os.environ.get("BOT_TOKEN", "")
        if not token and not non_interactive:
            token = getpass.getpass("BOT_TOKEN (Enter для локального запуска без бота): ").strip()
        if token:
            token = valid_token(token)
        try:
            fd = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            print("Существующий .env сохранён.")
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                tunnel = "off" if no_tunnel else "auto"
                mode = "full" if full else "lite"
                stream.write(
                    f"BOT_TOKEN={token}\nPUBLIC_URL=\nTG_PROXY=\nCASIK_PORT=8000\n"
                    f"TUNNEL_PROVIDER={tunnel}\nCASIK_MODE={mode}\n"
                )


def main() -> int:
    parser = argparse.ArgumentParser(prog="casik")
    commands = parser.add_subparsers(dest="command")
    installer = commands.add_parser("install", help="установить зависимости casik")
    installer.add_argument("--non-interactive", action="store_true")
    modes = installer.add_mutually_exclusive_group()
    modes.add_argument("--lite", action="store_true", help="режим по умолчанию")
    modes.add_argument("--full", action="store_true", help="подключить PostgreSQL и Redis")
    installer.add_argument("--no-tunnel", action="store_true")
    commands.add_parser("start", help="запустить casik в текущей консоли")
    commands.add_parser("doctor", help="проверить маршруты Telegram Bot API")
    portable = commands.add_parser("portable", help="настроить и запустить портативную сборку")
    portable.add_argument("--non-interactive", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "install":
            return install(args)
        if args.command == "portable":
            configure(args.non_interactive, no_tunnel=False, full=False)
            os.environ["CASIK_MODE"] = "lite"
            return subprocess.call([sys.executable, "-m", "backend.app.main", "start"], cwd=ROOT)
        if not PYTHON.is_file():
            raise ValueError("Сначала запустите install.bat или ./install.sh.")
        return subprocess.call(
            [str(PYTHON), "-m", "backend.app.main", args.command or "start"], cwd=ROOT
        )
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as error:
        print(f"Ошибка установки (код {error.returncode}). См. сообщения выше.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
