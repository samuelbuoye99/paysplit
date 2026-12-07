from hashlib import sha256
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.user import User
from app.models.virtual_account import VirtualAccount
from app.services.webhook_service import process_provider_event


def simulate_mock_assignment(
    db: Session,
    account: VirtualAccount,
    user: User,
    outcome: str
) -> dict:

    if account.provider != "mock":
        raise ValueError("This is not a mock virtual account")

    if account.account_status != "pending":
        raise ValueError("This account has already been processed")

    if outcome not in {"success", "failure"}:
        raise ValueError("Outcome must be success or failure")

    event_type = (
        "dedicatedaccount.assign.success"
        if outcome == "success"
        else "dedicatedaccount.assign.failed"
    )

    event_id = uuid4().hex

    event_hash = sha256(
        f"{account.id}:{event_type}:{event_id}".encode()
    ).hexdigest()

    customer = {
        "email": user.email,
        "customer_code": account.provider_customer_code
    }

    if outcome == "success":
        dedicated_account = {
            "id": f"mock_{uuid4().hex}",
            "assigned": True,
            "active": True,
            "account_number": f"MOCK{uuid4().hex[:8].upper()}",
            "account_name": (
                f"MOCK ACCOUNT - {user.first_name} {user.last_name}"
            ),
            "bank": {
                "name": "MOCK BANK - SIMULATED"
            }
        }

        identification = {"status": "success"}

    else:
        dedicated_account = {
            "assigned": False,
            "active": False
        }

        identification = {"status": "failed"}

    payload = {
        "event": event_type,
        "data": {
            "customer": customer,
            "dedicated_account": dedicated_account,
            "identification": identification
        }
    }

    result = process_provider_event(
        db=db,
        payload=payload,
        event_hash=event_hash,
        provider="mock"
    )

    return {
        "message": f"Mock account assignment {outcome}",
        "provider": "mock",
        "event_type": event_type,
        "processing_status": result["processing_status"],
        "identification_status": account.identification_status,
        "account_status": account.account_status,
        "account_number": account.account_number,
        "account_name": account.account_name,
        "bank_name": account.bank_name,
        "is_active": account.is_active
    }
