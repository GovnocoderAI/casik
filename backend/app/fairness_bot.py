"""Telegram commands for inspecting and rotating player commitments."""

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from backend.app.fairness import MAX_COUNTER, draw
from backend.app.fairness_store import Fairness, PendingRoundsError


def fairness_router(fairness: Fairness) -> Router:
    router = Router(name="fairness")

    @router.message(Command("fair"))
    async def fair(message: Message, command: CommandObject) -> None:
        if message.chat.type != "private" or message.from_user is None:
            return
        args = (command.args or "").split()
        user_id = message.from_user.id
        try:
            if not args:
                active = await fairness.active(user_id)
                await message.answer(
                    f"Commitment: {active.commitment}\nID: {active.id}\n"
                    f"Client seed: {active.client_seed}\nСледующий nonce: {active.next_nonce}\n\n"
                    "/fair rotate [новый_client_seed] — раскрыть старый seed и выпустить новый."
                )
            elif args[0] == "rotate" and len(args) <= 2:
                rotation = await fairness.rotate(user_id, args[1] if len(args) == 2 else None)
                await message.answer(
                    f"Раскрытый seed: {rotation.revealed.server_seed}\nID: {rotation.revealed.id}\n"
                    f"Новый commitment: {rotation.active.commitment}\nID: {rotation.active.id}"
                )
            else:
                await message.answer("Использование: /fair или /fair rotate [новый_client_seed].")
        except LookupError:
            await message.answer("Сначала отправь /start.")
        except PendingRoundsError:
            await message.answer("Сначала заверши раунды на текущем seed.")
        except ValueError:
            await message.answer("Client seed: 1–128 латинских букв, цифр, дефисов или подчёркиваний.")

    @router.message(Command("verify"))
    async def verify(message: Message, command: CommandObject) -> None:
        args = (command.args or "").split()
        if not 2 <= len(args) <= 3:
            await message.answer("Использование: /verify <ID seed> <nonce> [cursor].")
            return
        try:
            nonce = int(args[1])
            cursor = int(args[2]) if len(args) == 3 else 0
            if not (0 <= nonce <= MAX_COUNTER and 0 <= cursor <= MAX_COUNTER):
                raise ValueError
        except ValueError:
            await message.answer("Nonce и cursor должны быть неотрицательными целыми числами.")
            return
        proof = await fairness.proof(args[0])
        if proof is None or proof.server_seed is None:
            await message.answer("Seed не найден или ещё не раскрыт.")
        elif nonce >= proof.next_nonce:
            await message.answer("Для этого seed такой nonce не использовался.")
        else:
            value = draw(proof.server_seed, proof.client_seed, nonce, cursor)
            await message.answer(f"Commitment: {proof.commitment}\nРезультат: {value} / 4294967296")

    return router
