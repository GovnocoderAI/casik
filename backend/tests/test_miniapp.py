import asyncio
import hashlib
import hmac
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import httpx
from sqlalchemy import update

from backend.app.main import create_app
from backend.app.schema import users
from backend.app.wallet import Wallet

TOKEN = "123:test_token"


def signed_data(user_id: int, timestamp: int) -> str:
    fields = {"auth_date": str(timestamp), "user": json.dumps({"id": user_id, "first_name": "Player"})}
    message = "\n".join(f"{name}={value}" for name, value in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", TOKEN.encode(), "sha256")
    fields["hash"] = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class MiniAppTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("backend.app.main.ROOT", root))
        self.enterContext(patch.dict("os.environ", {"CASIK_MODE": "lite"}))
        app = create_app(TOKEN, polling=False)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://casik.test",
        ))
        self.storage = app.state.storage

    async def test_signed_login_and_replayed_bet_share_bot_wallet(self) -> None:
        wallet = self.storage.wallet
        await wallet.register(99, "Bot player")
        await wallet.debit(99, 100, "bot-stake")
        response = await self.client.post("/api/v1/auth/telegram", json={"init_data": signed_data(99, int(time()))})
        self.assertEqual(response.status_code, 200)
        headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        profile = await self.client.get("/api/v1/me", headers=headers)
        self.assertEqual(profile.json()["balance_rc"], "9900")
        quote = await self.client.get("/api/v1/games/dice", headers=headers)
        headers["Idempotency-Key"] = str(uuid4())
        body = {"seed_id": quote.json()["seed_id"], "stake_rc": "100", "side": "under", "chance": 50}
        first = await self.client.post("/api/v1/games/dice/bets", json=body, headers=headers)
        retry = await self.client.post("/api/v1/games/dice/bets", json=body, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), retry.json())
        self.assertEqual(str(await wallet.balance(99)), first.json()["balance"])
        headers["Idempotency-Key"] = str(uuid4())
        roulette = {"seed_id": body["seed_id"], "stake_rc": "100", "choice": "red"}
        first = await self.client.post("/api/v1/games/roulette/bets", json=roulette, headers=headers)
        retry = await self.client.post("/api/v1/games/roulette/bets", json=roulette, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), retry.json())
        self.assertEqual(first.json()["nonce"], "1")
        self.assertTrue(0 <= first.json()["roll"] <= 36)
        headers["Idempotency-Key"] = str(uuid4())
        slots = {"seed_id": body["seed_id"], "stake_rc": "100"}
        first = await self.client.post("/api/v1/games/slots/bets", json=slots, headers=headers)
        retry = await self.client.post("/api/v1/games/slots/bets", json=slots, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), retry.json())
        self.assertEqual(first.json()["nonce"], "2")
        self.assertEqual([len(row) for row in first.json()["grid"]], [5, 5, 5])
        headers["Idempotency-Key"] = str(uuid4())
        plinko = {"seed_id": body["seed_id"], "stake_rc": "100", "rows": 12, "risk": "high"}
        first = await self.client.post("/api/v1/games/plinko/bets", json=plinko, headers=headers)
        retry = await self.client.post("/api/v1/games/plinko/bets", json=plinko, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), retry.json())
        result = first.json()
        self.assertEqual(result["nonce"], "3")
        self.assertEqual(len(result["path"]), 12)
        self.assertEqual(result["path"].count("R"), result["pocket"])
        spins = [{**headers, "Idempotency-Key": str(uuid4())} for _ in range(4)]
        wheel = {"seed_id": body["seed_id"], "free": True}
        responses = await asyncio.gather(*(self.client.post("/api/v1/games/wheel/bets", json=wheel, headers=h) for h in spins))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409, 409, 409])
        winner = next(index for index, response in enumerate(responses) if response.status_code == 200)
        repeat = await self.client.post("/api/v1/games/wheel/bets", json=wheel, headers=spins[winner])
        self.assertEqual(repeat.json(), responses[winner].json())
        wheel = {**wheel, "free": False}
        paid = await self.client.post("/api/v1/games/wheel/bets", json=wheel, headers={**headers, "Idempotency-Key": str(uuid4())})
        self.assertEqual(paid.status_code, 200)
        self.assertEqual(paid.json()["nonce"], "5")
        self.assertEqual(int(paid.json()["balance"]), int(repeat.json()["balance"]) - 100 + int(paid.json()["payout"]))

    async def test_unsigned_stale_and_duplicate_data_do_not_register_accounts(self) -> None:
        now = int(time())
        valid = signed_data(99, now)
        cases = (valid.replace("99", "88", 1), signed_data(99, now - 301), valid + "&auth_date=0")
        for value in cases:
            response = await self.client.post("/api/v1/auth/telegram", json={"init_data": value})
            self.assertEqual(response.status_code, 401)
        self.assertIsNone(await self.storage.wallet.balance(99))
        self.assertEqual((await self.client.get("/api/v1/me")).status_code, 401)

    async def test_leaderboards_exclude_bans_and_non_game_rewards(self) -> None:
        login = await self.client.post("/api/v1/auth/telegram", json={"init_data": signed_data(99, int(time()))})
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        wallet = self.storage.wallet
        await wallet.register(100, "Leader")
        await wallet.register(101, "Blocked")
        await wallet.claim_daily(100)
        async with self.storage.database.begin() as db:
            await db.execute(update(users).where(users.c.telegram_id == 101).values(is_banned=True, balance=99999))
            now = int(time())
            await Wallet.record(db, 99, -100, "dice_bet", 9900, "test", now, game="dice")
            await Wallet.record(db, 100, 50, "dice_payout", 10300, "test", now, game="dice")
        balance = await self.client.get("/api/v1/leaderboards/balance?limit=1", headers=headers)
        weekly = await self.client.get("/api/v1/leaderboards/weekly?limit=1", headers=headers)
        self.assertEqual([(row["name"], row["rank"], row["is_you"]) for row in balance.json()["rows"]], [
            ("Leader", 1, False), ("Player", 2, True),
        ])
        self.assertEqual([row["score_rc"] for row in weekly.json()["rows"]], ["50", "-100"])
