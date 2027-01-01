"""Telegram Mini App authentication and the Dice HTTP entry point."""

import hashlib
import hmac
import os
from dataclasses import asdict
from time import time
from typing import Annotated, Literal
from urllib.parse import parse_qsl
from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from backend.app.dice import DiceBet, InstantBet
from backend.app.plinko import PlinkoBet, path
from backend.app.roulette import RouletteBet
from backend.app.slots import SlotsBet, grid
from backend.app.wheel import WheelBet

router = APIRouter(prefix="/api/v1")
SESSION_SECONDS = 900


class Player(BaseModel):
    id: int = Field(strict=True, gt=0, le=(1 << 52) - 1)
    first_name: str = Field(max_length=256)
    username: str | None = Field(default=None, max_length=64)


class Login(BaseModel):
    init_data: str = Field(min_length=1, max_length=8192)


class SlotsStake(BaseModel):
    seed_id: UUID
    stake_rc: str = Field(pattern=r"^[0-9]{1,6}$")


class Stake(SlotsStake):
    side: str
    chance: int = Field(strict=True, ge=1, le=95)


class RouletteStake(SlotsStake):
    choice: str = Field(max_length=5)


class PlinkoStake(SlotsStake):
    rows: int = Field(strict=True, ge=8, le=16)
    risk: Literal["low", "medium", "high"]


class WheelSpin(BaseModel):
    seed_id: UUID
    free: bool = Field(strict=True)


def telegram_player(init_data: str, bot_token: str, now: int) -> Player:
    pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True, max_num_fields=32, errors="strict")
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate fields")
    signature = fields.pop("hash", "")
    message = "\n".join(f"{name}={value}" for name, value in sorted(fields.items()))
    key = hmac.digest(b"WebAppData", bot_token.encode(), "sha256")
    expected = hmac.new(key, message.encode(), hashlib.sha256).hexdigest()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        raise ValueError("Invalid Telegram signature")
    issued = int(fields.get("auth_date", "0"))
    if not now - 300 <= issued <= now + 30:
        raise ValueError("Expired Telegram data")
    return Player.model_validate_json(fields.get("user", "null"))


def auth_keys(request: Request) -> tuple[str, bytes]:
    token = request.app.state.bot_token
    if not token:
        raise HTTPException(503, "Telegram login is not configured")
    configured = os.environ.get("CASIK_SESSION_SECRET")
    material = configured.encode() if configured else token.encode()
    return token, hmac.digest(material, b"casik:miniapp:session:v1", "sha256")


async def identity(request: Request, authorization: str = Header(default="")) -> int:
    _, key = auth_keys(request)
    scheme, _, credential = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credential or len(credential) > 2048:
        raise HTTPException(401, "Telegram login required")
    try:
        claims = jwt.decode(credential, key, algorithms=["HS256"], audience="casik-miniapp", options={
            "require": ["exp", "iat", "sub", "aud"],
        })
        user_id = int(claims["sub"])
    except (jwt.InvalidTokenError, ValueError) as error:
        raise HTTPException(401, "Session expired or invalid") from error
    banned, _ = await request.app.state.storage.wallet.access(user_id)
    if banned:
        raise HTTPException(403, "Player is blocked")
    return user_id


@router.post("/auth/telegram")
async def login(body: Login, request: Request, response: Response):
    token, key = auth_keys(request)
    now = int(time())
    try:
        player = telegram_player(body.init_data, token, now)
    except ValueError as error:
        raise HTTPException(401, "Invalid or expired Telegram data") from error
    wallet = request.app.state.storage.wallet
    banned, _ = await wallet.access(player.id)
    if banned:
        raise HTTPException(403, "Player is blocked")
    await wallet.register(player.id, player.first_name, player.username)
    access_token = jwt.encode({
        "sub": str(player.id), "aud": "casik-miniapp", "iat": now, "exp": now + SESSION_SECONDS,
    }, key, algorithm="HS256")
    response.headers["Cache-Control"] = "no-store"
    return {"access_token": access_token, "expires_in": SESSION_SECONDS}


@router.get("/me")
async def me(request: Request, response: Response, user_id: int = Depends(identity)):
    profile = await request.app.state.storage.wallet.profile(user_id)
    if profile is None:
        raise HTTPException(401, "Player no longer exists")
    response.headers["Cache-Control"] = "no-store"
    return {"first_name": profile.first_name, "balance_rc": str(profile.balance), "level": profile.level}


@router.get("/leaderboards/{category}")
async def leaderboard(
    category: Literal["balance", "weekly"], request: Request, response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 10, user_id: int = Depends(identity),
):
    rows = await request.app.state.storage.leaderboards.standings(category, user_id, limit)
    response.headers["Cache-Control"] = "no-store"
    return {"category": category, "rows": [asdict(row) for row in rows]}


@router.get("/games/dice")
@router.get("/games/roulette")
@router.get("/games/slots")
@router.get("/games/plinko")
@router.get("/games/wheel")
async def dice_quote(request: Request, response: Response, user_id: int = Depends(identity)):
    proof = await request.app.state.storage.fairness.active(user_id)
    response.headers["Cache-Control"] = "no-store"
    return {"seed_id": proof.id, "commitment": proof.commitment, "next_nonce": str(proof.next_nonce)}


@router.post("/games/dice/bets")
async def play_dice(
    body: Stake, request: Request, idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    user_id: int = Depends(identity),
):
    try:
        bet = DiceBet(int(body.stake_rc), body.side, body.chance)
    except ValueError as error:
        raise HTTPException(422, "Invalid Dice parameters") from error
    return await settle(request, user_id, idempotency_key, body.seed_id, bet)


@router.post("/games/roulette/bets")
async def play_roulette(
    body: RouletteStake, request: Request, idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    user_id: int = Depends(identity),
):
    try:
        bet = RouletteBet(int(body.stake_rc), body.choice)
    except ValueError as error:
        raise HTTPException(422, "Invalid roulette parameters") from error
    return await settle(request, user_id, idempotency_key, body.seed_id, bet)


@router.post("/games/slots/bets")
async def play_slots(
    body: SlotsStake, request: Request, idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    user_id: int = Depends(identity),
):
    try:
        bet = SlotsBet(int(body.stake_rc))
    except ValueError as error:
        raise HTTPException(422, "Invalid slots stake") from error
    return await settle(request, user_id, idempotency_key, body.seed_id, bet)


@router.post("/games/plinko/bets")
async def play_plinko(
    body: PlinkoStake, request: Request, idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    user_id: int = Depends(identity),
):
    try:
        bet = PlinkoBet(int(body.stake_rc), body.rows, body.risk)
    except ValueError as error:
        raise HTTPException(422, "Invalid Plinko parameters") from error
    return await settle(request, user_id, idempotency_key, body.seed_id, bet)


@router.post("/games/wheel/bets")
async def spin_wheel(
    body: WheelSpin, request: Request, idempotency_key: Annotated[UUID, Header(alias="Idempotency-Key")],
    user_id: int = Depends(identity),
):
    return await settle(request, user_id, idempotency_key, body.seed_id, WheelBet(body.free))


async def settle(request: Request, user_id: int, key: UUID, seed_id: UUID, bet: InstantBet):
    try:
        result = await request.app.state.storage.dice.play(user_id, f"miniapp:{key}", str(seed_id), bet)
    except (ValueError, LookupError) as error:
        raise HTTPException(409, "Commitment or request changed") from error
    if result is None:
        raise HTTPException(409, "Bet unavailable")
    payload = asdict(result)
    if isinstance(bet, SlotsBet):
        payload["grid"] = grid(result.roll)
    if isinstance(bet, PlinkoBet):
        payload["path"] = path(result.roll, bet.rows)
        payload["pocket"] = result.roll.bit_count()
    if isinstance(bet, WheelBet):
        payload["sector"] = result.roll + 1
    for field in ("balance", "payout", "nonce"):
        payload[field] = str(payload[field])
    return payload
