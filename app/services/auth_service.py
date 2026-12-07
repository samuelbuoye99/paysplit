import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.auth import UserRegister
from app.config import settings
from app.core.security import hash_password, verify_password
from app.models.password_reset import PasswordResetToken


def register_user(db: Session, user_data: UserRegister) -> User:
    email = str(user_data.email).strip().lower()

    existing_user = db.scalar(
        select(User).where(User.email == email)
    )

    if existing_user:
        raise ValueError("Email address is already registered")

    user = User(
        first_name=user_data.first_name.strip(),
        last_name=user_data.last_name.strip(),
        email=email,
        password_hash=hash_password(user_data.password),
        phone_number=user_data.phone_number
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    return user


def authenticate_user(
    db: Session,
    email: str,
    password: str
) -> User | None:
    normalized_email = email.strip().lower()

    user = db.scalar(
        select(User).where(User.email == normalized_email)
    )

    if not user:
        return None

    if not verify_password(password, user.password_hash):
        return None

    if not user.is_active:
        return None

    return user



RESET_TOKEN_MINUTES = 30


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def request_password_reset(db: Session, email: str) -> User | None:
    """Create a single-use reset token and queue the email.

    Returns the user (or None). The caller always answers the client
    the same way, so the endpoint cannot be used to find out which
    emails are registered.
    """
    user = db.scalar(
        select(User).where(User.email == email.strip().lower())
    )

    if user is None or not user.is_active:
        return None

    now = datetime.now(timezone.utc)

    # Invalidate older unused tokens.
    for old in db.scalars(
        select(PasswordResetToken).where(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None)
        )
    ):
        old.used_at = now

    token = secrets.token_urlsafe(32)

    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=_hash_token(token),
            expires_at=now + timedelta(minutes=RESET_TOKEN_MINUTES)
        )
    )

    link = f"{settings.app_base_url}/reset-password?token={token}"

    db.info.setdefault("outbox", []).append((
        user.email,
        "Reset your PaySplit password",
        f"Hi {user.first_name},\n\nUse this link to choose a new password "
        f"(valid for {RESET_TOKEN_MINUTES} minutes, one use):\n{link}\n\n"
        "If you did not ask for this, ignore this email."
    ))

    return user


def reset_password(db: Session, token: str, new_password: str) -> User:
    record = db.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == _hash_token(token))
        .with_for_update()
    )

    now = datetime.now(timezone.utc)

    if record is None or record.used_at is not None:
        raise ValueError("Invalid or expired reset token")

    expires_at = record.expires_at

    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at < now:
        raise ValueError("Invalid or expired reset token")

    user = db.get(User, record.user_id)
    user.password_hash = hash_password(new_password)
    record.used_at = now

    return user
