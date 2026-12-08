"""Pure domain rules; independent of HTTP and persistence."""

import hashlib
import hmac
import secrets

ALLOWED = {"new": {"in_progress"}, "in_progress": {"done"}, "done": set()}


def normalize_title(value: str) -> str:
    title = value.strip()
    if not 1 <= len(title) <= 120:
        raise ValueError("title must contain 1..120 characters")
    return title


def validate_priority(value: int) -> int:
    if type(value) is not int or not 1 <= value <= 5:
        raise ValueError("priority must be an integer in 1..5")
    return value


def transition_allowed(old: str, new: str) -> bool:
    return new in ALLOWED.get(old, set())


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()


def password_matches(password: str, salt: str, digest: str) -> bool:
    return hmac.compare_digest(hash_password(password, salt), digest)


def new_salt() -> str:
    return secrets.token_hex(16)


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
