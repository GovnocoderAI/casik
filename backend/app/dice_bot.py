"""Show Dice terms before accepting a Telegram bet."""

from uuid import UUID, uuid4

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from backend.app.bot_locale import text
from backend.app.dice import Dice, DiceBet


def dice_router(dice: Dice) -> Router:
    router = Router(name="dice")

    @router.message(Command("dice"))
    async def quote(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        try:
            stake, side, chance = (command.args or "").lower().split()
            bet = DiceBet(int(stake), side, int(chance))
        except ValueError:
            await message.answer(text(
                language, "Пример: /dice 100 under 50. Ставка 100–100 000 RC; шанс 1–95%; under или over.",
                "Example: /dice 100 under 50. Stake 100–100,000 RC; chance 1–95%; under or over.",
            ))
            return
        try:
            proof = await dice.fairness.active(message.from_user.id)
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        threshold = f"0–{bet.chance - 1}" if bet.side == "under" else f"{100 - bet.chance}–99"
        callback = f"d:{UUID(proof.id).hex}:{bet.stake}:{bet.side[0]}:{bet.chance}:{uuid4().hex[:12]}"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text=text(language, "Подтвердить ставку", "Confirm bet"), callback_data=callback,
        )]])
        await message.answer(text(
            language,
            f"Ставка: {bet.stake:,} RC. Выигрышные числа: {threshold} ({bet.chance}%).\n"
            f"Выплата при выигрыше: {bet.winning_payout:,} RC.\nCommitment: {proof.commitment}",
            f"Stake: {bet.stake:,} RC. Winning rolls: {threshold} ({bet.chance}%).\n"
            f"Winning payout: {bet.winning_payout:,} RC.\nCommitment: {proof.commitment}",
        ), reply_markup=keyboard)

    @router.callback_query(F.data.startswith("d:"))
    async def confirm(query: CallbackQuery) -> None:
        message = query.message
        if not isinstance(message, Message) or message.chat.type != "private" or message.chat.id != query.from_user.id:
            await query.answer()
            return
        banned, preferred = await dice.wallet.access(query.from_user.id)
        language = preferred or (query.from_user.language_code or "ru").split("-")[0]
        if banned:
            await query.answer(text(language, "Доступ ограничен.", "Access restricted."))
            return
        try:
            _, seed, stake, side, chance, quote_id = (query.data or "").split(":")
            bet = DiceBet(int(stake), {"u": "under", "o": "over"}[side], int(chance))
            result = await dice.play(query.from_user.id, f"telegram:{message.message_id}:{quote_id}", str(UUID(seed)), bet)
        except (ValueError, LookupError, KeyError):
            await query.answer(text(language, "Ставка устарела. Создай новую командой /dice.", "Bet expired. Use /dice again."))
            return
        if result is None:
            await query.answer(text(language, "Ставка недоступна. Проверь баланс.", "Bet unavailable. Check your balance."))
            return
        await query.answer()
        reply = text(
            language,
            f"Число: {result.roll:02}. Ставка: {bet.stake:,} RC. Выплата: {result.payout:,} RC.\n"
            f"Баланс: {result.balance:,} RC.\nSeed ID: {result.seed_id}\nNonce: {result.nonce}",
            f"Roll: {result.roll:02}. Stake: {bet.stake:,} RC. Payout: {result.payout:,} RC.\n"
            f"Balance: {result.balance:,} RC.\nSeed ID: {result.seed_id}\nNonce: {result.nonce}",
        )
        try:
            await message.edit_text(reply)
        except TelegramBadRequest as error:
            if "message is not modified" not in error.message.lower():
                raise

    return router
