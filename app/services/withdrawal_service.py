"""Withdrawals: moving a user's own money back out to their bank account.

Savings goals and the retained ("available") balance are the user's money
sitting inside PaySplit. Until now nothing could move it back out, so the
ledger could only ever grow. This adds that leg:

    AVAILABLE | SAVINGS:<id>  --debit-->  EXTERNAL  (payout to a bank)

The destination is a saved beneficiary (the user's own bank account), so the
account name was already resolved by the bank. Safety matches the rest of the
engine:

* the ``reference`` is fixed when the withdrawal is created and reused on
  every retry, so Paystack's duplicate-reference rule makes a double payout
  impossible;
* a failed/reversed payout posts a compensating ``refund`` entry exactly
  once and credits the money back to the account it came from
  (``savings_id`` on the transaction records which);
* withdrawals count against the same KYC daily transfer limit as
  beneficiary payouts.
"""
import uuid

from sqlalchemy.orm import Session

from app.models.beneficiary import Beneficiary
from app.models.savings import Savings
from app.models.transaction import Transaction
from app.models.user import User
from app.services import ledger_service as ledger
from app.services.limits_service import daily_limit, get_tier, remaining_daily_budget
from app.services.money import naira
from app.services.notification_service import notify


class WithdrawalError(Exception):
    """The withdrawal cannot be created (bad amount, unverified, ...)."""


def request_withdrawal(
    db: Session,
    user: User,
    *,
    amount: int,
    destination_beneficiary_id: uuid.UUID,
    savings_id: uuid.UUID | None = None,
) -> Transaction:
    """Create a payout to the user's bank account and debit the source.

    The transfer stays ``pending`` until the caller dispatches it after
    commit, exactly like a beneficiary transfer from a split.
    """
    if get_tier(db, user) == 0:
        raise WithdrawalError(
            "Complete identity verification before withdrawing funds"
        )

    if amount <= 0:
        raise WithdrawalError("Amount must be greater than zero")

    destination = db.get(Beneficiary, destination_beneficiary_id)

    if (
        destination is None
        or destination.user_id != user.id
        or not destination.is_active
        or not destination.recipient_code
    ):
        raise WithdrawalError("Withdrawal destination is not available")

    source = None

    if savings_id is not None:
        source = db.get(Savings, savings_id)

        if source is None or source.user_id != user.id:
            raise WithdrawalError("Savings goal not found")

    source_code = (
        ledger.AVAILABLE if source is None
        else ledger.savings_account(source.id)
    )
    available = ledger.balance(db, user.id, source_code)

    if amount > available:
        raise WithdrawalError(
            f"Only {naira(available)} is available in that account"
        )

    if amount > remaining_daily_budget(db, user):
        raise WithdrawalError(
            "This exceeds your remaining daily transfer limit of "
            f"{naira(daily_limit(get_tier(db, user)))}"
        )

    tx = Transaction(
        id=uuid.uuid4(),
        user_id=user.id,
        beneficiary_id=destination.id,
        savings_id=source.id if source is not None else None,
        transaction_type="withdrawal",
        amount=amount,
        status="pending",
        reference=f"wd-{uuid.uuid4().hex}",
        description=(
            f"Withdrawal to {destination.account_name} "
            f"({destination.bank_name})"
        )[:255]
    )
    db.add(tx)
    db.flush()

    ledger.post(
        db,
        transaction_id=tx.id,
        user_id=user.id,
        debit=source_code,
        credit=ledger.EXTERNAL,
        amount=amount,
        description=tx.description
    )

    # The source balance moved, so keep the goal row in step with the ledger.
    if source is not None:
        source.current_amount -= amount

        if (
            source.status == "completed"
            and source.current_amount < source.target_amount
        ):
            source.status = "active"

    notify(
        db, user, "withdrawal_requested", "Withdrawal started",
        f"Your withdrawal of {naira(amount)} to {destination.bank_name} "
        "is on its way."
    )

    return tx
