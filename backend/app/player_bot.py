"""Private player profile and recovery commands."""

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from backend.app.wallet import RESCUE_REWARD, Wallet


def player_router(wallet: Wallet) -> Router:
    router = Router(name="player")

    @router.message(Command("profile"))
    async def profile(message: Message) -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        account = await wallet.profile(message.from_user.id)
        if account is None:
            await message.answer("Сначала отправь /start.")
            return
        await message.answer(
            f"{account.first_name}\nБаланс: {account.balance:,} RC\n"
            f"Уровень: {account.level} · XP: {account.xp:,}"
        )

    @router.message(Command("rescue"))
    async def rescue(message: Message) -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        request_key = f"telegram:rescue:{message.chat.id}:{message.message_id}"
        try:
            balance = await wallet.rescue(message.from_user.id, request_key)
        except LookupError:
            await message.answer("Сначала отправь /start.")
            return
        if balance is None:
            await message.answer("Спасательный круг доступен при балансе ниже 100 RC, не чаще раза в 6 часов.")
            return
        await message.answer(f"Спасательный круг: +{RESCUE_REWARD:,} RC. Баланс: {balance:,} RC.")

    return router
