"""Envelope encryption: each secret gets a fresh data key; the data key is wrapped by a master key.

* ``LocalMasterKeyProvider`` wraps data keys with Fernet master keys from bootstrap secrets
  (``VAULT_MASTER_KEYS="kid1:<fernet>,kid0:<fernet>"`` — first is active, others decrypt only).
* ``AwsKmsKeyProvider`` wraps data keys with AWS KMS (``boto3`` installed in production images).
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
from typing import Protocol

from cryptography.fernet import Fernet


class MasterKeyProvider(Protocol):
    active_key_id: str

    async def wrap(self, data_key: bytes) -> tuple[str, str]: ...

    async def unwrap(self, wrapped: str, key_id: str) -> bytes: ...


class LocalMasterKeyProvider:
    def __init__(self, spec: str):
        self._keys: dict[str, Fernet] = {}
        order: list[str] = []
        for part in (p.strip() for p in (spec or "").split(",") if p.strip()):
            kid, _, key = part.partition(":")
            if not kid or not key:
                raise ValueError("VAULT_MASTER_KEYS entries must be 'key_id:fernet_key'")
            self._keys[kid] = Fernet(key.encode())
            order.append(kid)
        if not order:
            raise ValueError("VAULT_MASTER_KEYS is required for the local key provider")
        self.active_key_id = order[0]

    async def wrap(self, data_key: bytes) -> tuple[str, str]:
        return self._keys[self.active_key_id].encrypt(data_key).decode(), self.active_key_id

    async def unwrap(self, wrapped: str, key_id: str) -> bytes:
        if key_id not in self._keys:
            raise KeyError(f"Unknown master key id '{key_id}'")
        return self._keys[key_id].decrypt(wrapped.encode())


class AwsKmsKeyProvider:  # pragma: no cover - requires AWS
    def __init__(self, key_id: str):
        import boto3

        self.active_key_id = key_id
        self._kms = boto3.client("kms")

    async def wrap(self, data_key: bytes) -> tuple[str, str]:
        resp = await asyncio.to_thread(self._kms.encrypt, KeyId=self.active_key_id, Plaintext=data_key)
        return base64.b64encode(resp["CiphertextBlob"]).decode(), resp["KeyId"]

    async def unwrap(self, wrapped: str, key_id: str) -> bytes:
        resp = await asyncio.to_thread(self._kms.decrypt, CiphertextBlob=base64.b64decode(wrapped), KeyId=key_id)
        return resp["Plaintext"]


@dataclass(frozen=True)
class SealedSecret:
    ciphertext: str
    wrapped_data_key: str
    key_id: str


class EnvelopeCipher:
    def __init__(self, provider: MasterKeyProvider):
        self.provider = provider

    async def seal(self, plaintext: str) -> SealedSecret:
        data_key = Fernet.generate_key()
        ciphertext = Fernet(data_key).encrypt(plaintext.encode()).decode()
        wrapped, key_id = await self.provider.wrap(data_key)
        return SealedSecret(ciphertext, wrapped, key_id)

    async def open(self, ciphertext: str, wrapped_data_key: str, key_id: str) -> str:
        data_key = await self.provider.unwrap(wrapped_data_key, key_id)
        return Fernet(data_key).decrypt(ciphertext.encode()).decode()
