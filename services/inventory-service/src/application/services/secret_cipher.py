"""Encrypts license keys at rest (FR-INV-02) with Fernet; supports key rotation (MultiFernet)."""

from cryptography.fernet import Fernet, MultiFernet


class SecretCipher:
    def __init__(self, keys: str):
        parts = [k.strip() for k in keys.split(",") if k.strip()]
        if not parts:
            raise ValueError("INVENTORY_ENCRYPTION_KEY is required")
        self._f = MultiFernet([Fernet(k.encode()) for k in parts])

    def encrypt(self, value: str) -> str:
        return self._f.encrypt(value.encode()).decode()

    def decrypt(self, token: str) -> str:
        return self._f.decrypt(token.encode()).decode()
