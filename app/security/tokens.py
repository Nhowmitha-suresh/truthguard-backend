"""HS256 JWT access token and opaque refresh token utilities."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from app.exceptions import AuthenticationError


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * ((4 - len(encoded) % 4) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_access_token(
    *,
    subject: str,
    username: str,
    email: str,
    role: str,
    secret_key: str,
    expires_minutes: int,
) -> tuple[str, int]:
    """Create a signed HS256 JWT access token and return (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    exp = now + timedelta(minutes=expires_minutes)
    expires_in = int(expires_minutes * 60)

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": "truthguard",
        "sub": subject,
        "username": username,
        "email": email,
        "role": role,
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    header_segment = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_segment = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_segment}.{payload_segment}.{_b64url_encode(sig)}", expires_in


def decode_access_token(token: str, *, secret_key: str) -> dict[str, Any]:
    """Validate HS256 JWT signature, algorithm, issuer, and expiry strictly."""
    if not token or token.count(".") != 2:
        raise AuthenticationError("Invalid authentication token format.")

    header_segment, payload_segment, sig_segment = token.split(".", 2)
    try:
        header = json.loads(_b64url_decode(header_segment))
        payload = json.loads(_b64url_decode(payload_segment))
        provided_sig = _b64url_decode(sig_segment)
    except Exception as exc:
        raise AuthenticationError("Malformed authentication token.") from exc

    if not isinstance(header, dict) or header.get("alg") != "HS256" or header.get("typ") != "JWT":
        raise AuthenticationError("Unsupported token algorithm.")

    signing_input = f"{header_segment}.{payload_segment}".encode("ascii")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise AuthenticationError("Invalid token signature.")

    if not isinstance(payload, dict) or payload.get("iss") != "truthguard":
        raise AuthenticationError("Invalid token issuer.")

    exp = payload.get("exp")
    if not isinstance(exp, int) or exp <= int(datetime.now(UTC).timestamp()):
        raise AuthenticationError("Authentication token has expired.")

    if not payload.get("sub") or not payload.get("role"):
        raise AuthenticationError("Token missing required identity claims.")

    return payload


def generate_refresh_token() -> str:
    """Generate a high-entropy opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest for persisting refresh tokens without storing raw values."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
