
import hashlib
import hmac
import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.services.jobs import dispatch_transfers_job
from app.services.notification_service import clear_outbox, flush_outbox
from app.services.webhook_service import process_paystack_event

router = APIRouter(
    prefix="/api/v1/webhooks",
    tags=["Webhooks"]
)


@router.post("/paystack")
async def receive_paystack_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    raw_body = await request.body()

    received_signature = request.headers.get(
        "x-paystack-signature",
        ""
    )

    secret = settings.webhook_secret

    expected_signature = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha512
    ).hexdigest()

    if (
        len(received_signature) != 128
        or not hmac.compare_digest(
            expected_signature,
            received_signature.lower()
        )
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid Paystack webhook signature"
        )

    try:
        payload = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook JSON"
        ) from error

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook payload"
        )

    event_type = payload.get("event")

    if not isinstance(event_type, str) or not event_type:
        raise HTTPException(
            status_code=400,
            detail="Missing webhook event type"
        )

    event_hash = hashlib.sha256(raw_body).hexdigest()

    try:
        result = process_paystack_event(
            db=db,
            payload=payload,
            event_hash=event_hash
        )

        db.commit()
        flush_outbox(db)

        # Send any newly created transfers after the commit, so a failed
        # network call can never roll back the split itself.
        background_tasks.add_task(dispatch_transfers_job)

        return result

    except Exception as error:
        db.rollback()
        clear_outbox(db)
        raise HTTPException(
            status_code=500,
            detail="Webhook processing failed"
        ) from error
