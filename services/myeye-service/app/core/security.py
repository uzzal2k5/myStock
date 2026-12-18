"""Operator passwords (bcrypt) and session tokens (HS256 JWT bound to the operator's token version)."""

from __future__ import annotations

import asyncio
import hmac
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from common_errors import UnauthorizedError

_ROUNDS = 12
_DUMMY_HASH = bcrypt.hashpw(b"myeye-timing-equaliser", bcrypt.gensalt(_ROUNDS))
AUDIENCE = "myeye"
ALGORITHM = "HS256"


async def hash_password(password: str) -> str:
    return (await asyncio.to_thread(bcrypt.hashpw, password.encode(), bcrypt.gensalt(_ROUNDS))).decode()


async def verify_password(password: str, hashed: str | None) -> bool:
    """Constant-time-ish: a missing account still costs one bcrypt check."""
    target = hashed.encode() if hashed else _DUMMY_HASH
    ok = await asyncio.to_thread(bcrypt.checkpw, password.encode(), target)
    return ok and hashed is not None


def validate_password_policy(password: str) -> None:
    from common_errors import BadRequestError

    classes = sum(bool(any(f(c) for c in password)) for f in (str.islower, str.isupper, str.isdigit))
    classes += any(not c.isalnum() for c in password)
    if len(password) < 12 or classes < 3:
        raise BadRequestError("Password must be at least 12 characters and use 3 of: lower, upper, digit, symbol")


@dataclass(frozen=True)
class SessionClaims:
    operator_id: uuid.UUID
    username: str
    token_version: int
    expires_at: datetime


class TokenService:
    def __init__(self, secret: str, minutes: int):
        self.secret = secret
        self.minutes = minutes

    def issue(self, operator_id: uuid.UUID, username: str, token_version: int) -> tuple[str, datetime]:
        now = datetime.now(timezone.utc)
        exp = now + timedelta(minutes=self.minutes)
        token = jwt.encode({"sub": str(operator_id), "usr": username, "ver": token_version, "aud": AUDIENCE,
                            "iat": int(now.timestamp()), "exp": int(exp.timestamp()), "jti": uuid.uuid4().hex},
                           self.secret, algorithm=ALGORITHM)
        return token, exp

    def decode(self, token: str) -> SessionClaims:
        try:
            data = jwt.decode(token, self.secret, algorithms=[ALGORITHM], audience=AUDIENCE,
                              options={"require": ["sub", "exp", "ver", "aud"]})
            return SessionClaims(uuid.UUID(data["sub"]), str(data.get("usr", "")), int(data["ver"]),
                                 datetime.fromtimestamp(data["exp"], timezone.utc))
        except (jwt.PyJWTError, ValueError, KeyError) as exc:
            raise UnauthorizedError("Invalid or expired session") from exc


def constant_time_equals(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode(), b.encode())
