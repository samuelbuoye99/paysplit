"""Sending money to beneficiaries safely.

Safety rules:
  * The transfer `reference` is created once, when the split runs, and is
    reused for every retry. Paystack rejects a duplicate reference, so a
    retry can never pay a beneficiary twice.
  * We never mark a transfer failed on an ambiguous error (timeout,
    5xx). We verify by reference first, and otherwise leave it pending to
    retry later.
  * Funds are taken out of COLLECTION when the split runs. A failed or
    reversed transfer posts a compensating 'refund' entry exactly once.

Withdrawals (money the user takes back out of AVAILABLE or a savings goal)
travel the same road: they are `withdrawal` transactions with the same
reference discipline and the same exactly-once refund, except the money is
credited back to the account it came from.
"""
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.beneficiary import Beneficiary
from app.models.transaction import Transaction
from app.models.user import User
from app.services import ledger_service as ledger
from app.services import paystack_sync
from app.services.money import naira
from app.services.notification_service import notify
from app.services.paystack_client import PaystackAPIError

logger = logging.getLogger("paysplit.payouts")

_FINAL = {"failed", "reversed"}
_OUTBOUND = ("beneficiary_transfer", "withdrawal")


def _is_ambiguous(error: PaystackAPIError) -> bool:
    return error.status_code is None or error.status_code >= 500


def _is_duplicate(error: PaystackAPIError) -> bool:
    return "reference" in str(error).lower() and (
        "exist" in str(error).lower() or "duplicate" in str(error).lower()
    )


def _refund_credit_for(tx: Transaction) -> str:
    """Where a failed payout's money goes back to."""
    if tx.transaction_type == "withdrawal":
        return (
            ledger.AVAILABLE if tx.savings_id is None
            else ledger.savings_account(tx.savings_id)
        )

    return ledger.COLLECTION


def mark_failed(
    db: Session,
    tx: Transaction,
    reason: str,
    *,
    new_status: str = "failed"
) -> None:
    """Move a transfer to failed/reversed and give the money back, once."""
    if tx.status in _FINAL:
        return

    tx.status = new_status

    refund_reference = f"{tx.reference}-refund"[:100]

    already = db.scalar(
        select(Transaction.id).where(Transaction.reference == refund_reference)
    )

    if already is None:
        refund = Transaction(
            id=uuid.uuid4(),
            user_id=tx.user_id,
            split_rule_id=tx.split_rule_id,
            beneficiary_id=tx.beneficiary_id,
            split_run_id=tx.split_run_id,
            transaction_type="refund",
            amount=tx.amount,
            status="successful",
            reference=refund_reference,
            description=f"Refund of failed transfer: {reason}"[:255]
        )
        db.add(refund)
        db.flush()

        ledger.post(
            db,
            transaction_id=refund.id,
            user_id=tx.user_id,
            debit=ledger.EXTERNAL,
            credit=_refund_credit_for(tx),
            amount=tx.amount,
            description=refund.description
        )

        # A refunded savings withdrawal is money owed back to the goal.
        if tx.transaction_type == "withdrawal" and tx.savings_id is not None:
            from app.models.savings import Savings

            goal = db.get(Savings, tx.savings_id)

            if goal is not None:
                goal.current_amount = min(
                    goal.current_amount + tx.amount, goal.target_amount
                )
                if goal.current_amount >= goal.target_amount:
                    goal.status = "completed"

    user = db.get(User, tx.user_id)

    if user is not None:
        notify(
            db,
            user,
            "transfer_failed",
            "Transfer failed",
            f"Your transfer of {naira(tx.amount)} could not be completed "
            f"({reason}). The money is back in your PaySplit account."
        )


def apply_provider_status(
    db: Session,
    tx: Transaction,
    provider_status: str,
    *,
    transfer_code: str | None = None,
    reason: str = "provider reported a failure"
) -> None:
    """Idempotently apply a status reported by Paystack (response,
    webhook or verification)."""
    if transfer_code and not tx.provider_reference:
        tx.provider_reference = transfer_code

    provider_status = (provider_status or "").lower()

    if provider_status == "success":
        if tx.status in ("pending", "processing"):
            tx.status = "successful"

    elif provider_status in ("pending", "processing", "received", "queued"):
        if tx.status == "pending":
            tx.status = "processing"

    elif provider_status == "failed":
        mark_failed(db, tx, reason)

    elif provider_status == "reversed":
        mark_failed(db, tx, "transfer reversed", new_status="reversed")

    elif provider_status == "otp":
        mark_failed(
            db, tx,
            "transfer needs OTP approval; disable transfer OTP in the "
            "Paystack dashboard"
        )


def dispatch_transfer(db: Session, tx_id, client=None) -> None:
    """Send one pending transfer. Safe to call repeatedly."""
    tx = db.scalar(
        select(Transaction)
        .where(Transaction.id == tx_id)
        .with_for_update(skip_locked=True)
    )

    # Locked by another worker, or already handled.
    if tx is None or tx.status != "pending":
        return

    beneficiary = db.get(Beneficiary, tx.beneficiary_id)

    if beneficiary is None or not beneficiary.recipient_code:
        mark_failed(db, tx, "destination is not set up for transfers")
        return

    client = client or paystack_sync.get_paystack()

    try:
        data = client.initiate_transfer(
            amount=tx.amount,
            recipient_code=beneficiary.recipient_code,
            reference=tx.reference,
            reason=tx.description or "PaySplit transfer",
            db=db
        ) or {}

    except PaystackAPIError as error:
        if _is_ambiguous(error) or _is_duplicate(error):
            # Do not guess. Ask Paystack what happened to this reference.
            try:
                data = client.verify_transfer(tx.reference, db=db) or {}
            except PaystackAPIError:
                logger.warning("Transfer %s left pending", tx.reference)
                return
        else:
            mark_failed(db, tx, str(error)[:150])
            return

    apply_provider_status(
        db,
        tx,
        data.get("status", ""),
        transfer_code=data.get("transfer_code"),
        reason=data.get("message") or "transfer failed"
    )


def dispatch_pending_transfers(db: Session, client=None) -> int:
    """Send every pending transfer, committing after each one."""
    ids = db.scalars(
        select(Transaction.id).where(
            Transaction.transaction_type.in_(_OUTBOUND),
            Transaction.status == "pending"
        )
    ).all()

    handled = 0

    for tx_id in ids:
        try:
            dispatch_transfer(db, tx_id, client)
            db.commit()
            handled += 1

        except Exception:
            db.rollback()
            logger.exception("Dispatch failed for %s", tx_id)

    return handled


def reconcile_processing_transfers(db: Session, client=None) -> int:
    """Ask Paystack about transfers stuck in 'processing' (missed webhook)."""
    client = client or paystack_sync.get_paystack()

    transactions = db.scalars(
        select(Transaction).where(
            Transaction.transaction_type.in_(_OUTBOUND),
            Transaction.status == "processing"
        )
    ).all()

    updated = 0

    for tx in transactions:
        try:
            data = client.verify_transfer(tx.reference, db=db) or {}
            apply_provider_status(
                db,
                tx,
                data.get("status", ""),
                transfer_code=data.get("transfer_code")
            )
            db.commit()
            updated += 1

        except Exception:
            db.rollback()
            logger.exception("Reconcile failed for %s", tx.reference)

    return updated
