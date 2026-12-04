"""Argon2id password hashing, strength validation, and cryptographic token utilities."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from config import get_settings

_UPPER_RE = re.compile(r"[A-Z]")
_LOWER_RE = re.compile(r"[a-z]")
_DIGIT_RE = re.compile(r"[0-9]")
_SPECIAL_RE = re.compile(r"[^A-Za-z0-9]")


def _get_hasher() -> PasswordHasher:
    settings = get_settings()
    if settings.app_env == "testing":
        return PasswordHasher(
            time_cost=2,
            memory_cost=19456,
            parallelism=1,
            hash_len=32,
            salt_len=16,
            type=Type.ID,
        )
    return PasswordHasher(
        time_cost=3,
        memory_cost=65536,
        parallelism=2,
        hash_len=32,
        salt_len=16,
        type=Type.ID,
    )


def validate_password_strength(password: str) -> None:
    """Enforce password complexity requirements before hashing."""
    if len(password) < 8 or len(password) > 128:
        raise ValueError("Password must be between 8 and 128 characters long.")
    if not (
        _UPPER_RE.search(password)
        and _LOWER_RE.search(password)
        and _DIGIT_RE.search(password)
        and _SPECIAL_RE.search(password)
    ):
        raise ValueError(
            "Password must include uppercase, lowercase, digit, and special character."
        )


def hash_password(password: str) -> str:
    return _get_hasher().hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _get_hasher().verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _get_hasher().check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def generate_secure_token(num_bytes: int = 32) -> str:
    return secrets.token_urlsafe(num_bytes)


def generate_invite_code() -> str:
    """Generate a high-entropy URL-safe invitation code."""
    return secrets.token_urlsafe(24)


def hash_token(raw_token: str) -> str:
    """Hash a token/code with SHA-256 before database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_compare(val_a: str, val_b: str) -> bool:
    return hmac.compare_digest(val_a.encode("utf-8"), val_b.encode("utf-8"))
