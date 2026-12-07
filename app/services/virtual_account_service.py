from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.user import User
from app.models.kyc import KYC
from app.models.virtual_account import VirtualAccount
from app.schemas.virtual_account import VirtualAccountRequest
from app.services.paystack_client import (
    PaystackClient,
    PaystackAPIError
)


CONSENT_VERSION = "1.0"


async def create_virtual_account(
    db: Session,
    user: User,
    request: VirtualAccountRequest
) -> dict:

    provider = settings.dva_provider.lower()

    if provider not in {"mock", "paystack"}:
        raise ValueError("Unsupported virtual account provider")

    # 1. Require completed KYC.
    kyc = db.scalar(
        select(KYC).where(KYC.user_id == user.id)
    )

    if not kyc or kyc.overall_status != "verified":
        raise ValueError("Complete KYC verification first")

    # 2. Validate customer information.
    if not user.email:
        raise ValueError("A valid email address is required")

    if not user.first_name or not user.last_name:
        raise ValueError("Your full name is required")

    if request.consent is not True:
        raise ValueError("Consent is required")

    # 3. Prevent duplicate requests for this provider.
    existing = db.scalar(
        select(VirtualAccount).where(
            VirtualAccount.user_id == user.id,
            VirtualAccount.provider == provider
        )
    )

    if existing:
        raise ValueError(
            f"A {provider} virtual account request already exists"
        )

    # 4. Check phone number ownership.
    phone_owner = db.scalar(
        select(User).where(
            User.phone_number == request.phone_number,
            User.id != user.id
        )
    )

    if phone_owner:
        raise ValueError(
            "This phone number is already associated with another user"
        )

    # 5. Save consent and create pending account.
    consent_time = datetime.now(timezone.utc)

    user.phone_number = request.phone_number

    account = VirtualAccount(
        user_id=user.id,
        provider=provider,
        identification_status="pending",
        account_status="pending",
        consent_at=consent_time,
        consent_version=CONSENT_VERSION,
        is_active=False
    )

    db.add(account)

    try:
        db.commit()
        db.refresh(account)

    except IntegrityError:
        db.rollback()
        raise ValueError(
            "A virtual account request or phone number already exists"
        )

    # 6. Mock provider: wait for simulated asynchronous assignment.
    if provider == "mock":
        return {
            "message": "Mock virtual account request accepted. "
                       "Assignment is pending simulation.",
            "provider": "mock",
            "identification_status": account.identification_status,
            "account_status": account.account_status,
            "is_active": account.is_active
        }

    # 7. Real Paystack provider.
    payload = {
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone": request.phone_number,
        "preferred_bank": request.preferred_bank,
        "country": "NG",
        "account_number": request.account_number,
        "bvn": request.bvn,
        "bank_code": request.bank_code
    }

    client = PaystackClient()

    try:
        result = await client.request(
            "POST",
            "/dedicated_account/assign",
            json_data=payload
        )

    except PaystackAPIError:
        raise

    return {
        "message": result.get(
            "message",
            "Virtual account assignment is processing"
        ),
        "provider": "paystack",
        "identification_status": account.identification_status,
        "account_status": account.account_status,
        "is_active": account.is_active
    }
