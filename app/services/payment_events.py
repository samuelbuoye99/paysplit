"""Paystack payment webhooks: pay-ins (charge.success) and transfer results."""
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.transaction import Transaction
from app.models.user import User
from app.models.virtual_account import VirtualAccount
from app.models.webhook_event import WebhookEvent
from app.services import ledger_service as ledger
from app.services.money import naira
from app.services.notification_service import notify
from app.services.payout_service import apply_provider_status
from app.services.split_service import SplitBlocked, SplitError, run_split

PAYMENT_EVENTS = {
    "charge.success",
    "transfer.success",
    "transfer.failed",
    "transfer.reversed",
}


def _find_account(db: Session, data: dict) -> VirtualAccount | None:
    """Find the collection account a pay-in belongs to.

    Account numbers are unique, so the provider is not part of the lookup:
    that keeps real Paystack pay-ins and simulated ones on the same path.
    """
    customer = data.get("customer") or {}
    authorization = data.get("authorization") or {}

    receiver = authorization.get("receiver_bank_account_number")

    if receiver:
        account = db.scalar(
            select(VirtualAccount).where(
                VirtualAccount.account_number == str(receiver)
            )
        )
        if account:
            return account

    code = customer.get("customer_code")

    if code:
        return db.scalar(
            select(VirtualAccount).where(
                VirtualAccount.provider_customer_code == code
            )
        )

    return None


def _handle_pay_in(db: Session, data: dict) -> str:
    provider_ref = str(data.get("reference") or "")
    amount = data.get("amount")

    if (
        not provider_ref
        or not isinstance(amount, int)
        or isinstance(amount, bool)
        or amount <= 0
        or data.get("status") != "success"
        or (data.get("currency") or "NGN") != "NGN"
    ):
        return "ignored"

    account = _find_account(db, data)

    if account is None or not account.is_active:
        return "unmatched"

    reference = f"dep-{provider_ref}"[:100]

    # Replays of the same payment are a no-op.
    if db.scalar(
        select(Transaction.id).where(Transaction.reference == reference)
    ):
        return "duplicate"

    user = db.get(User, account.user_id)

    tx = Transaction(
        id=uuid.uuid4(),
        user_id=user.id,
        transaction_type="salary_deposit",
        amount=amount,
        status="successful",
        reference=reference,
        provider_reference=provider_ref,
        description="Salary received in your PaySplit account"
    )
    db.add(tx)
    db.flush()

    ledger.post(
        db,
        transaction_id=tx.id,
        user_id=user.id,
        debit=ledger.EXTERNAL,
        credit=ledger.COLLECTION,
        amount=amount,
        description=tx.description
    )

    notify(
        db, user, "salary_received", "Salary received",
        f"{naira(amount)} arrived in your collection account."
    )

    try:
        run_split(
            db,
            user,
            cycle_key=f"deposit:{provider_ref}",
            trigger="deposit",
            amount=amount
        )

    except SplitBlocked:
        notify(
            db, user, "split_blocked", "Verification needed",
            f"We received {naira(amount)} but cannot split or send it "
            "until your identity verification is complete. "
            "The money is safe in your account."
        )

    except SplitError:
        pass

    return "processed"


def _handle_transfer_event(db: Session, event_type: str, data: dict) -> str:
    reference = data.get("reference")

    if not reference:
        return "ignored"

    tx = db.scalar(
        select(Transaction)
        .where(
            Transaction.reference == reference,
            Transaction.transaction_type.in_(
                ("beneficiary_transfer", "withdrawal")
            )
        )
        .with_for_update()
    )

    if tx is None:
        return "unmatched"

    status = event_type.split(".", 1)[1]  # success | failed | reversed

    apply_provider_status(
        db,
        tx,
        status,
        transfer_code=data.get("transfer_code"),
        reason=data.get("reason") or "transfer failed"
    )

    return "processed"


def process_payment_event(db: Session, payload: dict, event_hash: str) -> dict:
    event_type = payload["event"]
    data = payload.get("data") or {}

    event = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.provider == "paystack",
            WebhookEvent.event_hash == event_hash
        )
    )

    if event is not None:
        return {"status": "success", "message": "Duplicate event ignored"}

    event = WebhookEvent(
        provider="paystack",
        event_type=event_type,
        event_hash=event_hash,
        processing_status="received"
    )
    db.add(event)

    if event_type == "charge.success":
        outcome = _handle_pay_in(db, data)
    else:
        outcome = _handle_transfer_event(db, event_type, data)

    event.processing_status = (
        "processed" if outcome in ("processed", "duplicate") else outcome
    )
    event.processed_at = datetime.now(UTC)
    db.flush()

    return {
        "status": "success",
        "message": "Webhook processed",
        "processing_status": event.processing_status
    }
