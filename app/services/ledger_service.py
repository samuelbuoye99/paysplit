"""Double-entry ledger helpers.

Account codes (per user):
  EXTERNAL            money outside PaySplit (bank, salary source, payouts)
  COLLECTION          the user's collection account: money waiting to be split
  AVAILABLE           money the user keeps (unallocated remainder)
  SAVINGS:<savings>   one per savings goal

Convention: balance(account) = credits - debits.
Every transaction posts equal debits and credits, so for each user the sum
of ALL balances (including EXTERNAL) is always exactly zero.
"""
import uuid

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models.ledger import LedgerEntry

EXTERNAL = "EXTERNAL"
COLLECTION = "COLLECTION"
AVAILABLE = "AVAILABLE"


def savings_account(savings_id) -> str:
    return f"SAVINGS:{savings_id}"


def post(
    db: Session,
    *,
    transaction_id: uuid.UUID,
    user_id: uuid.UUID,
    debit: str,
    credit: str,
    amount: int,
    description: str | None = None
) -> None:
    if amount <= 0:
        raise ValueError("Ledger amount must be positive")

    db.add_all([
        LedgerEntry(
            transaction_id=transaction_id,
            user_id=user_id,
            account_code=debit,
            entry_type="debit",
            amount=amount,
            description=description
        ),
        LedgerEntry(
            transaction_id=transaction_id,
            user_id=user_id,
            account_code=credit,
            entry_type="credit",
            amount=amount,
            description=description
        ),
    ])

    # Sessions run with autoflush off: flush so balance queries see it.
    db.flush()


def balance(db: Session, user_id, account_code: str) -> int:
    signed = case(
        (LedgerEntry.entry_type == "credit", LedgerEntry.amount),
        else_=-LedgerEntry.amount
    )

    total = db.scalar(
        select(func.coalesce(func.sum(signed), 0)).where(
            LedgerEntry.user_id == user_id,
            LedgerEntry.account_code == account_code
        )
    )

    return int(total or 0)


def balances_by_account(db: Session, user_id) -> dict[str, int]:
    signed = case(
        (LedgerEntry.entry_type == "credit", LedgerEntry.amount),
        else_=-LedgerEntry.amount
    )

    rows = db.execute(
        select(LedgerEntry.account_code, func.sum(signed))
        .where(LedgerEntry.user_id == user_id)
        .group_by(LedgerEntry.account_code)
    ).all()

    return {code: int(total) for code, total in rows}


def is_balanced(db: Session, user_id) -> bool:
    """True when total debits equal total credits for the user."""
    debits = db.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.user_id == user_id,
            LedgerEntry.entry_type == "debit"
        )
    )
    credits = db.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.user_id == user_id,
            LedgerEntry.entry_type == "credit"
        )
    )
    return int(debits or 0) == int(credits or 0)
