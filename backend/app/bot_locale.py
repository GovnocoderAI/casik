"""Resolve the player's language and reject commands from banned accounts."""

from aiogram import BaseMiddleware

from backend.app.wallet import Wallet

DISCLAIMER_RU = (
    "Это симулятор. RC — виртуальные очки без денежной ценности. "
    "Проект создан для развлечения и изучения механик."
)
DISCLAIMER_EN = (
    "This is a simulator. RC are virtual points with no monetary value. "
    "The project is for entertainment and learning how the mechanics work."
)


def text(language: str, ru: str, en: str) -> str:
    return en if language == "en" else ru


class PlayerAccess(BaseMiddleware):
    def __init__(self, wallet: Wallet) -> None:
        self.wallet = wallet

    async def __call__(self, handler, event, data):
        account = event.from_user
        if account is None:
            return await handler(event, data)
        banned, preferred = await self.wallet.access(account.id)
        language = preferred if preferred in ("ru", "en") else (
            "en" if (account.language_code or "").split("-")[0].lower() == "en" else "ru"
        )
        if banned:
            return await event.answer(text(language, "Доступ к casik ограничен.", "Access to casik is restricted."))
        data["language"] = language
        return await handler(event, data)
