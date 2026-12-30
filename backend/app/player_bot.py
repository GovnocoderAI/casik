"""Private player profile and recovery commands."""

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from backend.app.bot_locale import text
from backend.app.leaderboards import Leaderboards
from backend.app.wallet import RESCUE_REWARD, Wallet


def player_router(wallet: Wallet, leaderboards: Leaderboards) -> Router:
    router = Router(name="player")

    @router.message(Command("top"))
    async def top(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.from_user is None:
            return
        category = (command.args or "balance").strip().lower()
        if category not in {"balance", "weekly"}:
            await message.answer(text(language, "Использование: /top или /top weekly.", "Usage: /top or /top weekly."))
            return
        rows = await leaderboards.standings(category, message.from_user.id)
        header = (text(language, "Топ по балансу", "Balance leaderboard") if category == "balance"
                  else text(language, "Игровой результат за неделю (UTC)", "Weekly game profit (UTC)"))
        lines = [header]
        for row in rows:
            name = " ".join(row.name.split())[:40]
            marker = text(language, " (ты)", " (you)") if row.is_you else ""
            lines.append(f"{row.rank}. {name} — {int(row.score_rc):,} RC{marker}")
        if not rows:
            lines.append(text(language, "Пока нет результатов.", "No results yet."))
        await message.answer("\n".join(lines))

    @router.message(Command("profile"))
    async def profile(message: Message, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        account = await wallet.profile(message.from_user.id)
        if account is None:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        await message.answer(
            f"{account.first_name}\n" + text(
                language, f"Баланс: {account.balance:,} RC\nУровень: {account.level} · XP: {account.xp:,}",
                f"Balance: {account.balance:,} RC\nLevel: {account.level} · XP: {account.xp:,}",
            )
        )

    @router.message(Command("rescue"))
    async def rescue(message: Message, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        request_key = f"telegram:rescue:{message.chat.id}:{message.message_id}"
        try:
            balance = await wallet.rescue(message.from_user.id, request_key)
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        if balance is None:
            await message.answer(text(
                language, "Спасательный круг доступен при балансе ниже 100 RC, не чаще раза в 6 часов.",
                "Rescue is available below 100 RC, at most once every 6 hours.",
            ))
            return
        await message.answer(text(
            language, f"Спасательный круг: +{RESCUE_REWARD:,} RC. Баланс: {balance:,} RC.",
            f"Rescue: +{RESCUE_REWARD:,} RC. Balance: {balance:,} RC.",
        ))

    @router.message(Command("daily"))
    async def daily(message: Message, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        try:
            reward = await wallet.claim_daily(message.from_user.id)
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        if reward is None:
            await message.answer(text(
                language, "Награда сейчас недоступна. Новый день начинается в 00:00 UTC.",
                "Reward is unavailable right now. A new day starts at 00:00 UTC.",
            ))
            return
        await message.answer(text(
            language, f"Награда: +{reward.amount:,} RC. Серия: {reward.streak}/7. Баланс: {reward.balance:,} RC.",
            f"Reward: +{reward.amount:,} RC. Streak: {reward.streak}/7. Balance: {reward.balance:,} RC.",
        ))

    @router.message(Command("settings"))
    async def settings(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        requested = (command.args or "").strip().lower()
        if requested not in ("ru", "en"):
            await message.answer(text(
                language, "Язык: русский. Для смены: /settings en или /settings ru.",
                "Language: English. To change it: /settings en or /settings ru.",
            ))
        elif await wallet.set_language(message.from_user.id, requested):
            await message.answer(text(requested, "Установлен русский язык.", "Language set to English."))
        else:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))

    return router
