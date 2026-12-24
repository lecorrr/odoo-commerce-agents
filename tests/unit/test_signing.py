import hashlib
import hmac

import pytest
from hypothesis import given
from hypothesis import strategies as st

from commerce_hub.core import signing

NOW = 1_798_000_000
SECRET = "test-secret"


@given(st.binary())
def test_a_signed_body_is_accepted_and_a_changed_one_is_not(body: bytes) -> None:
    header = signing.sign(SECRET, body, NOW)
    assert signing.is_signed(SECRET, body, header, NOW + 10)
    assert not signing.is_signed(SECRET, body + b" ", header, NOW + 10)
    assert not signing.is_signed("another", body, header, NOW + 10)


def test_a_recorded_request_expires() -> None:
    header = signing.sign(SECRET, b"{}", NOW)
    assert signing.is_signed(SECRET, b"{}", header, NOW + 300)
    assert not signing.is_signed(SECRET, b"{}", header, NOW + 301)
    assert not signing.is_signed(SECRET, b"{}", header, NOW - 301)


@pytest.mark.parametrize("header", ["", "t=", "v1=abc", "t=x,v1=y", "t=1,v1=", "t=²,v1=x", ",,,"])
def test_a_broken_header_is_a_no_and_not_a_crash(header: str) -> None:
    assert not signing.is_signed(SECRET, b"{}", header, NOW)


def test_the_signature_of_odoo_is_the_same() -> None:
    """The other side of the pair is written in the Odoo module, by this formula."""
    digest = hmac.new(SECRET.encode(), f"{NOW}.".encode() + b"{}", hashlib.sha256).hexdigest()
    assert signing.sign(SECRET, b"{}", NOW) == f"t={NOW},v1={digest}"


@given(st.text())
def test_what_we_gave_away_is_recognised(value: str) -> None:
    sealed = signing.seal(SECRET, "chat", value)
    assert signing.unseal(SECRET, "chat", sealed) == (value or None)
    assert signing.unseal(SECRET, "1c", sealed) is None  # made for another door
    assert signing.unseal("another", "chat", sealed) is None
    assert signing.unseal(SECRET, "chat", "x" + sealed) is None
    assert signing.unseal(SECRET, "chat", sealed[:-1]) is None


@pytest.mark.parametrize("sealed", ["", ".", "a.", ".a", "a", "a.ї"])
def test_a_broken_seal_is_a_no_and_not_a_crash(sealed: str) -> None:
    assert signing.unseal(SECRET, "chat", sealed) is None


def test_the_signature_of_meta() -> None:
    body = '{"entry":[],"text":"Є намет?"}'.encode()
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert signing.is_signed_by_meta(SECRET, body, f"sha256={digest}")
    assert not signing.is_signed_by_meta(SECRET, body, digest)
    assert not signing.is_signed_by_meta(SECRET, body, "")
