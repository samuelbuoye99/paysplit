"""KYC tiers and daily disbursement limits."""
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.kyc import KYC
from app.models.transaction import Transaction
from app.models.user import User


def get_tier(db: Session, user: User) -> int:
    """0 = not verified (no disbursement)
    1 = partially verified (NIN or BVN only): low daily limit
    2 = fully verified (NIN, BVN, liveness, face match): full limit
    """
    kyc = db.scalar(select(KYC).where(KYC.user_id == user.id))

    if kyc is None:
        return 0

    if kyc.overall_status == "verified":
        return 2

    if kyc.nin_status == "verified" or kyc.bvn_status == "verified":
        return 1

    return 0


def daily_limit(tier: int) -> int:
    if tier >= 2:
        return settings.tier2_daily_limit

    if tier == 1:
        return settings.tier1_daily_limit

    return 0


DISBURSING_TYPES = ("beneficiary_transfer", "withdrawal")


def disbursed_today(db: Session, user: User) -> int:
    """Beneficiary transfers and withdrawals created today that were not
    failed/reversed. Savings moves are internal and not counted."""
    start = datetime.now(UTC).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    total = db.scalar(
        select(func.coalesce(func.sum(Transaction.amount), 0)).where(
            Transaction.user_id == user.id,
            Transaction.transaction_type.in_(DISBURSING_TYPES),
            Transaction.status.in_(("pending", "processing", "successful")),
            Transaction.created_at >= start
        )
    )

    return int(total or 0)


def remaining_daily_budget(db: Session, user: User) -> int:
    tier = get_tier(db, user)
    return max(daily_limit(tier) - disbursed_today(db, user), 0)
