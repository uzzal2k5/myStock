import pytest

from app.models.tenant_domain import challenge_name, challenge_value, normalize_domain


@pytest.mark.parametrize("raw,expected", [
    ("Inventory.Acme.COM.", "inventory.acme.com"),
    ("  portal.acme.co.uk ", "portal.acme.co.uk"),
    ("bücher.example.de", "xn--bcher-kva.example.de"),
])
def test_normalize_accepts(raw, expected):
    assert normalize_domain(raw) == expected


@pytest.mark.parametrize("raw", ["", "acme", "https://acme.com", "acme.com/x", "acme.com:8443", "192.168.1.1",
                                 "*.acme.com", "-a.acme.com", "a_b.acme.com", "acme.123", "box.localhost",
                                 "a." * 130 + "com", "user@acme.com"])
def test_normalize_rejects(raw):
    with pytest.raises(ValueError):
        normalize_domain(raw)


def test_challenge():
    assert challenge_name("a.acme.com") == "_mystock-challenge.a.acme.com"
    assert challenge_value("abc") == "mystock-verify=abc"
