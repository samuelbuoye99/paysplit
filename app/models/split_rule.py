import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    String,
    Boolean,
    Integer,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    CheckConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SplitRule(Base):
    __tablename__ = "split_rules"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "name",
            name="uq_split_rule_user_name"
        ),
        CheckConstraint(
            "allocation_type IN ('fixed', 'percentage')",
            name="ck_split_rule_allocation_type"
        ),
        CheckConstraint(
            "amount > 0",
            name="ck_split_rule_amount_positive"
        ),
        CheckConstraint(
            "allocation_type != 'percentage' OR amount <= 10000",
            name="ck_split_rule_percentage_max"
        ),
        CheckConstraint(
            "beneficiary_id IS NULL OR savings_id IS NULL",
            name="ck_split_rule_single_destination"
        )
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

    beneficiary_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("beneficiaries.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    savings_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("savings.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )

    allocation_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    # Fixed amount in kobo or percentage in basis points.
    # 1000 basis points = 10%.
    amount: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )

    priority: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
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
