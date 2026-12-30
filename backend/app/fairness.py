"""Commitment and deterministic draws for versioned game rules."""

import hashlib
import hmac
import re
import secrets

DRAW_SPACE = 1 << 32
MAX_COUNTER = (1 << 63) - 1
CLIENT_SEED = re.compile(r"[A-Za-z0-9_-]{1,128}")


def new_server_seed() -> str:
    return secrets.token_hex(32)


def commitment(server_seed: str) -> str:
    return hashlib.sha256(server_seed.encode("ascii")).hexdigest()


def draw(server_seed: str, client_seed: str, nonce: int, cursor: int) -> int:
    if not CLIENT_SEED.fullmatch(client_seed):
        raise ValueError("Invalid client seed")
    if not (0 <= nonce <= MAX_COUNTER and 0 <= cursor <= MAX_COUNTER):
        raise ValueError("Invalid draw counters")
    message = f"{client_seed}:{nonce}:{cursor}".encode("ascii")
    digest = hmac.digest(server_seed.encode("ascii"), message, "sha256")
    return int.from_bytes(digest[:4], "big")
