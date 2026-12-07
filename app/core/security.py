
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from app.config import settings

# Initialize the recommended password hashing algorithm
password_hash = PasswordHash.recommended()


def _secret() -> str:
    """The JWT signing key (validated to exist at startup)."""
    return settings.jwt_secret_key.get_secret_value()


# Hash a user's password
def hash_password(password: str) -> str:
    return password_hash.hash(password)


# Verify a password against its stored hash
def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:
    return password_hash.verify(plain_password, hashed_password)


# Generate a JWT access token
def create_access_token(subject: str) -> str:
    expires_at = datetime.now(UTC) + timedelta(
        minutes=settings.access_token_expire_minutes
    )

    payload = {
        "sub": subject,
        "exp": expires_at,
        "typ": "access"
    }

    return jwt.encode(
        payload,
        _secret(),
        algorithm=settings.jwt_algorithm
    )


# Generate a longer-lived refresh token
def create_refresh_token(subject: str) -> str:
    expires_at = datetime.now(UTC) + timedelta(
        days=settings.refresh_token_expire_days
    )

    return jwt.encode(
        {"sub": subject, "exp": expires_at, "typ": "refresh"},
        _secret(),
        algorithm=settings.jwt_algorithm
    )


def _decode(token: str, expected_type: str) -> dict:
    payload = jwt.decode(
        token,
        _secret(),
        algorithms=[settings.jwt_algorithm]
    )

    if payload.get("typ") != expected_type:
        raise jwt.InvalidTokenError("Wrong token type")

    return payload


# Decode and validate a JWT access token
def decode_access_token(token: str) -> dict:
    return _decode(token, "access")


# Decode and validate a JWT refresh token
def decode_refresh_token(token: str) -> dict:
    return _decode(token, "refresh")
