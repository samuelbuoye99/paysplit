from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User
from app.models.virtual_account import VirtualAccount
from app.models.webhook_event import WebhookEvent


SUPPORTED_EVENTS = {
    "customeridentification.success",
    "customeridentification.failed",
    "dedicatedaccount.assign.success",
    "dedicatedaccount.assign.failed",
}


def process_provider_event(
    db: Session,
    payload: dict,
    event_hash: str,
    provider: str,
) -> dict:

    event_type = payload["event"]
    data = payload.get("data") or {}

    if event_type.startswith("customeridentification."):
        customer = data
    elif event_type.startswith("dedicatedaccount.assign."):
        customer = data.get("customer") or {}
    else:
        customer = {}

    email = customer.get("email")
    customer_code = customer.get("customer_code")

    # Check for duplicate events for this provider.
    event = db.scalar(
        select(WebhookEvent).where(
            WebhookEvent.provider == provider,
            WebhookEvent.event_hash == event_hash
        )
    )

    if event and event.processing_status != "unmatched":
        return {
            "status": "success",
            "message": "Duplicate event ignored"
        }

    if event is None:
        event = WebhookEvent(
            provider=provider,
            event_type=event_type,
            event_hash=event_hash,
            processing_status="received"
        )
        db.add(event)

    # Ignore unsupported event types.
    if event_type not in SUPPORTED_EVENTS:
        event.processing_status = "ignored"
        event.processed_at = datetime.now(timezone.utc)
        db.flush()

        return {
            "status": "success",
            "message": "Unsupported event ignored",
            "processing_status": "ignored"
        }

    # Find the account by customer code first.
    account = None

    if customer_code:
        account = db.scalar(
            select(VirtualAccount)
            .where(
                VirtualAccount.provider == provider,
                VirtualAccount.provider_customer_code == customer_code
            )
            .with_for_update()
        )

    # Fall back to email.
    if account is None and email:
        account = db.scalar(
            select(VirtualAccount)
            .join(User, VirtualAccount.user_id == User.id)
            .where(
                User.email == email,
                VirtualAccount.provider == provider
            )
            .with_for_update()
        )

    now = datetime.now(timezone.utc)

    if account is None:
        event.processing_status = "unmatched"

    else:
        account_email = db.scalar(
            select(User.email).where(User.id == account.user_id)
        )

        # Check for conflicting customer information.
        if (
            email
            and account_email
            and email.lower() != account_email.lower()
        ):
            event.processing_status = "requires_review"

        elif (
            customer_code
            and account.provider_customer_code
            and customer_code != account.provider_customer_code
        ):
            event.processing_status = "requires_review"

        else:
            if customer_code and not account.provider_customer_code:
                account.provider_customer_code = customer_code

            if event_type == "customeridentification.success":
                account.identification_status = "verified"
                event.processing_status = "processed"

            elif event_type == "customeridentification.failed":
                if not account.is_active:
                    account.identification_status = "failed"
                    account.account_status = "failed"

                event.processing_status = "processed"

            elif event_type == "dedicatedaccount.assign.success":
                dedicated_account = data.get("dedicated_account") or {}
                bank = dedicated_account.get("bank") or {}

                account_number = dedicated_account.get("account_number")
                account_name = dedicated_account.get("account_name")
                bank_name = bank.get("name")

                if (
                    dedicated_account.get("assigned") is not True
                    or dedicated_account.get("active") is not True
                    or not account_number
                    or not account_name
                    or not bank_name
                ):
                    event.processing_status = "requires_review"

                else:
                    account.account_number = account_number
                    account.account_name = account_name
                    account.bank_name = bank_name
                    account.account_status = "active"
                    account.is_active = True

                    identification = data.get("identification") or {}

                    if identification.get("status") == "success":
                        account.identification_status = "verified"

                    provider_account_id = dedicated_account.get("id")

                    if provider_account_id is not None:
                        account.provider_account_id = str(
                            provider_account_id
                        )

                    event.processing_status = "processed"

            elif event_type == "dedicatedaccount.assign.failed":
                if not account.is_active:
                    account.account_status = "failed"

                    identification = data.get("identification") or {}

                    if identification.get("status") == "failed":
                        account.identification_status = "failed"

                event.processing_status = "processed"

    event.processed_at = now

    # The caller manages commit and rollback.
    db.flush()

    return {
        "status": "success",
        "message": "Webhook processed",
        "processing_status": event.processing_status
    }


def process_paystack_event(
    db: Session,
    payload: dict,
    event_hash: str
) -> dict:

    from app.services.payment_events import (
        PAYMENT_EVENTS,
        process_payment_event
    )

    if payload.get("event") in PAYMENT_EVENTS:
        return process_payment_event(db, payload, event_hash)

    return process_provider_event(
        db=db,
        payload=payload,
        event_hash=event_hash,
        provider="paystack"
    )
