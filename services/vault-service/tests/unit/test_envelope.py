import pytest
from cryptography.fernet import Fernet

from src.application.services.envelope_encryption import EnvelopeCipher, LocalMasterKeyProvider


async def test_seal_open_roundtrip_and_rotation():
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    legacy = EnvelopeCipher(LocalMasterKeyProvider(f"v1:{old}"))
    sealed = await legacy.seal("hunter2")
    assert "hunter2" not in sealed.ciphertext and sealed.key_id == "v1"
    rotated = EnvelopeCipher(LocalMasterKeyProvider(f"v2:{new},v1:{old}"))
    assert await rotated.open(sealed.ciphertext, sealed.wrapped_data_key, sealed.key_id) == "hunter2"
    assert (await rotated.seal("x")).key_id == "v2"


def test_bad_key_spec():
    with pytest.raises(ValueError):
        LocalMasterKeyProvider("")
    with pytest.raises(ValueError):
        LocalMasterKeyProvider("nokeyid")


async def test_unknown_key_id():
    c = EnvelopeCipher(LocalMasterKeyProvider(f"a:{Fernet.generate_key().decode()}"))
    s = await c.seal("x")
    with pytest.raises(KeyError):
        await c.open(s.ciphertext, s.wrapped_data_key, "zzz")
