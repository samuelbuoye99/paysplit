import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    String,
    DateTime,
    ForeignKey
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class KYC(Base):
    __tablename__ = "kyc_records"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False
    )

    # Individual verification statuses
    nin_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False
    )

    bvn_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False
    )

    liveness_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False
    )

    # Face matching status
    face_match_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False
    )

    # Overall KYC status
    overall_status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False
    )

    # Verification provider information
    provider: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True
    )

    nin_reference: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    bvn_reference: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    liveness_reference: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    face_match_reference: Mapped[str | None] = mapped_column(
        String(255),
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
