"""bcrypt password hashing (cost 12)."""

from __future__ import annotations

import asyncio

import bcrypt

_ROUNDS = 12
# Pre-computed hash used to equalise timing when the user does not exist.
_DUMMY_HASH = bcrypt.hashpw(b"timing-equaliser-password", bcrypt.gensalt(_ROUNDS))


class PasswordHasher:
    def __init__(self, rounds: int = _ROUNDS):
        self.rounds = rounds

    async def hash(self, password: str) -> str:
        return (await asyncio.to_thread(bcrypt.hashpw, password.encode(), bcrypt.gensalt(self.rounds))).decode()

    async def verify(self, password: str, password_hash: str | None) -> bool:
        target = password_hash.encode() if password_hash else _DUMMY_HASH
        ok = await asyncio.to_thread(bcrypt.checkpw, password.encode(), target)
        return ok and password_hash is not None
