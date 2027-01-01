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
from backend.app.plinko import PlinkoBet, path
from backend.app.roulette import RouletteBet
from backend.app.slots import SlotsBet, grid
from backend.app.wheel import WheelBet

SYMBOLS = dict(zip("ABCDXS", ("🍒", "🍋", "🍇", "🔔", "⭐", "💎"), strict=True))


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

    @router.message(Command("roulette"))
    async def roulette(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        try:
            stake, choice = (command.args or "").lower().split()
            bet = RouletteBet(int(stake), choice)
            proof = await dice.fairness.active(message.from_user.id)
        except ValueError:
            await message.answer(text(
                language, "Пример: /roulette 100 red. Варианты: 0–36, red, black, odd, even, low, high.",
                "Example: /roulette 100 red. Options: 0–36, red, black, odd, even, low, high.",
            ))
            return
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        callback = f"r:{UUID(proof.id).hex}:{bet.stake}:{bet.choice}:{uuid4().hex[:12]}"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text=text(language, "Подтвердить ставку", "Confirm bet"), callback_data=callback,
        )]])
        await message.answer(text(
            language,
            f"Рулетка: {bet.stake:,} RC на {bet.choice}. Выплата: {bet.winning_payout:,} RC при выигрыше.",
            f"Roulette: {bet.stake:,} RC on {bet.choice}. Winning payout: {bet.winning_payout:,} RC.",
        ) + f"\nCommitment: {proof.commitment}", reply_markup=keyboard)

    @router.message(Command("slots"))
    async def slots(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        try:
            bet = SlotsBet(int(command.args or ""))
            proof = await dice.fairness.active(message.from_user.id)
        except ValueError:
            await message.answer(text(language, "Пример: /slots 100. Ставка 100–100 000 RC, кратно 100.",
                                      "Example: /slots 100. Stake 100–100,000 RC in multiples of 100."))
            return
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        callback = f"s:{UUID(proof.id).hex}:{bet.stake}:{uuid4().hex[:12]}"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text=text(language, "Подтвердить ставку", "Confirm bet"), callback_data=callback,
        )]])
        await message.answer(text(language, f"Слоты: {bet.stake:,} RC, 20 линий.",
                                  f"Slots: {bet.stake:,} RC, 20 paylines.")
                             + f"\nCommitment: {proof.commitment}", reply_markup=keyboard)

    @router.message(Command("plinko"))
    async def plinko(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        try:
            stake, rows, risk = (command.args or "").lower().split()
            bet = PlinkoBet(int(stake), int(rows), risk)
            proof = await dice.fairness.active(message.from_user.id)
        except ValueError:
            await message.answer(text(language, "Пример: /plinko 100 12 medium. Ряды: 8–16; риск: low, medium или high.",
                                      "Example: /plinko 100 12 medium. Rows: 8–16; risk: low, medium or high."))
            return
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        callback = f"p:{UUID(proof.id).hex}:{bet.stake}:{bet.rows}:{bet.risk[0]}:{uuid4().hex[:12]}"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text=text(language, "Подтвердить ставку", "Confirm bet"), callback_data=callback,
        )]])
        await message.answer(text(
            language, f"Plinko: {bet.stake:,} RC, рядов: {bet.rows}, риск: {bet.risk}. Максимум: {bet.winning_payout:,} RC.",
            f"Plinko: {bet.stake:,} RC, {bet.rows} rows, {bet.risk} risk. Maximum: {bet.winning_payout:,} RC.",
        ) + f"\nCommitment: {proof.commitment}", reply_markup=keyboard)

    @router.message(Command("wheel"))
    async def wheel(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        mode = (command.args or "free").strip().lower()
        if mode not in ("free", "paid"):
            await message.answer(text(language, "Использование: /wheel или /wheel paid.", "Usage: /wheel or /wheel paid."))
            return
        bet = WheelBet(mode == "free")
        try:
            proof = await dice.fairness.active(message.from_user.id)
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
            return
        callback = f"w:{UUID(proof.id).hex}:{bet.stake}:{uuid4().hex[:12]}"
        keyboard = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
            text=text(language, "Вращать", "Spin"), callback_data=callback,
        )]])
        prizes = ", ".join(map(str, bet.prizes))
        await message.answer(text(
            language, f"Колесо: {bet.stake} RC. Равновероятные сектора: {prizes} RC.",
            f"Wheel: {bet.stake} RC. Equally likely sectors: {prizes} RC.",
        ) + f"\nCommitment: {proof.commitment}", reply_markup=keyboard)

    @router.callback_query(F.data.regexp(r"^[drspw]:"))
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
            game, seed, stake, *terms, quote_id = (query.data or "").split(":")
            if game == "r":
                choice, = terms
                bet = RouletteBet(int(stake), choice)
            elif game == "s" and not terms:
                bet = SlotsBet(int(stake))
            elif game == "p":
                rows, risk = terms
                bet = PlinkoBet(int(stake), int(rows), {"l": "low", "m": "medium", "h": "high"}[risk])
            elif game == "w" and not terms:
                bet = WheelBet(stake == "0")
                if stake != str(bet.stake):
                    raise ValueError("Invalid wheel price")
            else:
                side, chance = terms
                bet = DiceBet(int(stake), {"u": "under", "o": "over"}[side], int(chance))
            result = await dice.play(query.from_user.id, f"telegram:{message.message_id}:{quote_id}", str(UUID(seed)), bet)
        except (ValueError, LookupError, KeyError):
            await query.answer(text(language, "Ставка устарела. Создай новую.", "Bet expired. Create a new one."))
            return
        if result is None:
            if isinstance(bet, WheelBet) and bet.free:
                await query.answer(text(language, "Бесплатное вращение недоступно. Следующий день — в 00:00 UTC.",
                                        "Free spin unavailable. A new day starts at 00:00 UTC."))
            else:
                await query.answer(text(language, "Ставка недоступна. Проверь баланс.", "Bet unavailable. Check your balance."))
            return
        await query.answer()
        board = ""
        if isinstance(bet, SlotsBet):
            board = "\n".join(" ".join(SYMBOLS[symbol] for symbol in row) for row in grid(result.roll))
        if isinstance(bet, PlinkoBet):
            board = path(result.roll, bet.rows).replace("L", "↙").replace("R", "↘")
        if isinstance(bet, WheelBet):
            board = text(language, f"Сектор: {result.roll + 1}/10", f"Sector: {result.roll + 1}/10")
        outcome = board or text(language, f"Число: {result.roll:02}.", f"Roll: {result.roll:02}.")
        reply = outcome + "\n" + text(
            language,
            f"Ставка: {bet.stake:,} RC. Выплата: {result.payout:,} RC.\n"
            f"Баланс: {result.balance:,} RC.\nSeed ID: {result.seed_id}\nNonce: {result.nonce}",
            f"Stake: {bet.stake:,} RC. Payout: {result.payout:,} RC.\n"
            f"Balance: {result.balance:,} RC.\nSeed ID: {result.seed_id}\nNonce: {result.nonce}",
        )
        try:
            await message.edit_text(reply)
        except TelegramBadRequest as error:
            if "message is not modified" not in error.message.lower():
                raise

    return router
