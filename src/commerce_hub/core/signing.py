"""Signatures of webhooks. A comparison takes the same time whether it fails early or late."""

import hashlib
import hmac

TOLERANCE_SECONDS = 300


def _hexdigest(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes, timestamp: int) -> str:
    """The header that our own services put on a webhook."""
    return f"t={timestamp},v1={_hexdigest(secret, f'{timestamp}.'.encode() + body)}"


def is_signed(secret: str, body: bytes, header: str, now: float) -> bool:
    """Whether the body came from somebody who has the secret, and recently.

    The time is under the signature, so a request that was recorded cannot be played again later.
    """
    parts = dict(part.split("=", 1) for part in header.split(",") if "=" in part)
    timestamp = parts.get("t", "")
    if not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12):
        return False
    expected = _hexdigest(secret, f"{timestamp}.".encode() + body)
    fresh = abs(now - int(timestamp)) <= TOLERANCE_SECONDS
    return same(expected, parts.get("v1", "")) and fresh


def is_signed_by_meta(app_secret: str, body: bytes, header: str) -> bool:
    """X-Hub-Signature-256 over the body exactly as it arrived."""
    return same("sha256=" + _hexdigest(app_secret, body), header)


def seal(secret: str, purpose: str, value: str) -> str:
    """A value that we give away and can recognise when it comes back: a cookie, a token.

    The purpose is under the signature, so what was sealed for one door does not open another.
    """
    return f"{value}.{_hexdigest(secret, f'{purpose}:{value}'.encode())}"


def unseal(secret: str, purpose: str, sealed: str) -> str | None:
    value = sealed.rpartition(".")[0]
    return value if value and same(seal(secret, purpose, value), sealed) else None


def same(expected: str, given: str) -> bool:
    return hmac.compare_digest(expected.encode(), given.encode())
