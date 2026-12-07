import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    String,
    Integer,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    CheckConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SplitRun(Base):
    """One execution of the split engine for one pay cycle.

    The unique (user_id, cycle_key) constraint is what guarantees that the
    same cycle can never run twice, even with concurrent workers.
    """

    __tablename__ = "split_runs"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "cycle_key",
            name="uq_split_run_user_cycle"
        ),
        CheckConstraint(
            "trigger IN ('deposit', 'scheduled', 'manual')",
            name="ck_split_run_trigger"
        ),
        CheckConstraint(
            "status IN ('completed', 'completed_with_issues')",
            name="ck_split_run_status"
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

    cycle_key: Mapped[str] = mapped_column(
        String(150),
        nullable=False
    )

    trigger: Mapped[str] = mapped_column(
        String(20),
        nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(30),
        default="completed",
        nullable=False
    )

    # All amounts in kobo. total = allocated + retained.
    total_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    allocated_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    retained_amount: Mapped[int] = mapped_column(Integer, nullable=False)

    notes: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
