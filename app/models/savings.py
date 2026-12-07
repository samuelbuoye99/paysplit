import uuid
from datetime import datetime, timezone, date

from sqlalchemy import (
    String,
    Integer,
    DateTime,
    Date,
    ForeignKey,
    CheckConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Savings(Base):
    __tablename__ = "savings"

    __table_args__ = (
        CheckConstraint(
            "target_amount > 0",
            name="ck_savings_target_positive"
        ),
        CheckConstraint(
            "current_amount >= 0",
            name="ck_savings_current_nonnegative"
        ),
        CheckConstraint(
            "current_amount <= target_amount",
            name="ck_savings_current_lte_target"
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name="ck_savings_status"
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

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    target_amount: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    current_amount: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False
    )

    target_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="active",
        nullable=False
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
