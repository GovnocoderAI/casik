"""Telegram commands for inspecting and rotating player commitments."""

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from backend.app.bot_locale import text
from backend.app.fairness import MAX_COUNTER, draw
from backend.app.fairness_store import Fairness, PendingRoundsError


def fairness_router(fairness: Fairness) -> Router:
    router = Router(name="fairness")

    @router.message(Command("fair"))
    async def fair(message: Message, command: CommandObject, language: str = "ru") -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        args = (command.args or "").split()
        user_id = message.from_user.id
        try:
            if not args:
                active = await fairness.active(user_id)
                await message.answer(
                    f"Commitment: {active.commitment}\nID: {active.id}\n"
                    f"Client seed: {active.client_seed}\n" + text(
                        language,
                        f"Следующий nonce: {active.next_nonce}\n\n/fair rotate [client_seed] — раскрыть старый seed.",
                        f"Next nonce: {active.next_nonce}\n\n/fair rotate [client_seed] — reveal the old seed.",
                    )
                )
            elif args[0] == "rotate" and len(args) <= 2:
                rotation = await fairness.rotate(user_id, args[1] if len(args) == 2 else None)
                await message.answer(text(
                    language,
                    f"Раскрытый seed: {rotation.revealed.server_seed}\nID: {rotation.revealed.id}\n"
                    f"Новый commitment: {rotation.active.commitment}\nID: {rotation.active.id}",
                    f"Revealed seed: {rotation.revealed.server_seed}\nID: {rotation.revealed.id}\n"
                    f"New commitment: {rotation.active.commitment}\nID: {rotation.active.id}",
                ))
            else:
                await message.answer(text(language, "Использование: /fair или /fair rotate [client_seed].", "Usage: /fair or /fair rotate [client_seed]."))
        except LookupError:
            await message.answer(text(language, "Сначала отправь /start.", "Send /start first."))
        except PendingRoundsError:
            await message.answer(text(language, "Сначала заверши раунды на текущем seed.", "Finish rounds on the current seed first."))
        except ValueError:
            await message.answer(text(language, "Client seed: 1–128 латинских букв, цифр, дефисов или подчёркиваний.", "Client seed: 1–128 Latin letters, digits, hyphens or underscores."))

    @router.message(Command("verify"))
    async def verify(message: Message, command: CommandObject, language: str = "ru") -> None:
        args = (command.args or "").split()
        if not 2 <= len(args) <= 3:
            await message.answer(text(language, "Использование: /verify <ID seed> <nonce> [cursor].", "Usage: /verify <seed ID> <nonce> [cursor]."))
            return
        try:
            nonce = int(args[1])
            cursor = int(args[2]) if len(args) == 3 else 0
            if not (0 <= nonce <= MAX_COUNTER and 0 <= cursor <= MAX_COUNTER):
                raise ValueError
        except ValueError:
            await message.answer(text(language, "Nonce и cursor должны быть неотрицательными целыми числами.", "Nonce and cursor must be nonnegative integers."))
            return
        proof = await fairness.proof(args[0])
        if proof is None or proof.server_seed is None:
            await message.answer(text(language, "Seed не найден или ещё не раскрыт.", "Seed is unknown or has not been revealed."))
        elif nonce >= proof.next_nonce:
            await message.answer(text(language, "Для этого seed такой nonce не использовался.", "This nonce was not used for that seed."))
        else:
            value = draw(proof.server_seed, proof.client_seed, nonce, cursor)
            label = text(language, "Результат", "Result")
            await message.answer(f"Commitment: {proof.commitment}\n{label}: {value} / 4294967296")

    return router
