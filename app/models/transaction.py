import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Transaction(Base):
    __tablename__ = "transactions"

    __table_args__ = (
        CheckConstraint(
            "amount > 0",
            name="ck_transaction_amount_positive"
        ),
        CheckConstraint(
            "transaction_type IN "
            "('salary_deposit', 'split_allocation', "
            "'beneficiary_transfer', 'savings_deposit', 'withdrawal', 'refund')",
            name="ck_transaction_type"
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'processing', 'successful', 'failed', 'reversed')",
            name="ck_transaction_status"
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

    split_rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("split_rules.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    beneficiary_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("beneficiaries.id", ondelete="SET NULL"),
        nullable=True
    )

    savings_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("savings.id", ondelete="SET NULL"),
        nullable=True
    )

    split_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("split_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    transaction_type: Mapped[str] = mapped_column(
        String(30),
        nullable=False
    )

    # Kobo. BigInteger: 32 bits overflowed at ~21 million NGN.
    amount: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="NGN",
        nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        nullable=False
    )

    reference: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True
    )

    provider_reference: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True
    )

    description: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False
    )
