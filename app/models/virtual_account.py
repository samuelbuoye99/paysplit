import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    String,
    Boolean,
    DateTime,
    ForeignKey,
    UniqueConstraint
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class VirtualAccount(Base):
    __tablename__ = "virtual_accounts"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "provider",
            name="uq_virtual_account_user_provider"
        ),
        UniqueConstraint(
            "provider",
            "account_number",
            name="uq_virtual_account_provider_number"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    provider: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    provider_customer_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    provider_account_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    identification_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        nullable=False
    )

    account_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        server_default="pending",
        nullable=False
    )

    account_number: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True
    )

    account_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    bank_name: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False
    )

    consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )

    consent_version: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )
