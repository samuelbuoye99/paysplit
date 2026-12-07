"""Sandbox simulation endpoints.

These exist so the whole product can be demonstrated with **no provider
account**: no Paystack dashboard, no KYC vendor sign-up, no real money. They
are only enabled when the matching provider is set to ``mock``
(``PAYMENTS_PROVIDER=mock`` / ``DVA_PROVIDER=mock``); with real provider keys
configured every route here returns 404, so they can never be used against
live money.

Nothing here is a shortcut around the money engine:

* a simulated pay-in goes through the same ``payment_events._handle_pay_in``
  code path as a signed Paystack webhook (ledger, split, transfers);
* a simulated transfer outcome goes through ``_handle_transfer_event``, the
  same function the webhook calls (status change, exactly-once refund,
  notification).

See docs/SANDBOX_SIMULATION.md.
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.core.dependencies import get_current_user
from app.database import get_db
from app.models.user import User
from app.models.virtual_account import VirtualAccount
from app.services import mock_payment_provider
from app.services.jobs import dispatch_transfers_job

router = APIRouter(prefix="/api/v1/sandbox", tags=["Sandbox simulation"])


def _require_mock_payments():
    if (
        settings.payments_provider.lower() != "mock"
        and settings.dva_provider.lower() != "mock"
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Sandbox simulation is disabled: a real payments provider is "
            "configured. Set PAYMENTS_PROVIDER=mock to use it."
        )


class SimulatePayIn(BaseModel):
    amount: int = Field(gt=0, description="Amount in kobo")

    reference: str | None = Field(
        default=None,
        max_length=100,
        description="Reuse a previous reference to prove a replay is a "
                    "no-op (the same protection a real webhook gets)."
    )


class SimulateTransfer(BaseModel):
    reference: str = Field(min_length=4, max_length=100)
    outcome: str = Field(pattern="^(success|failed)$")


@router.post("/pay-in")
def simulate_salary_pay_in(
    data: SimulatePayIn,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Simulate salary landing in your collection account. Triggers the split."""
    _require_mock_payments()

    account = db.scalar(
        select(VirtualAccount).where(
            VirtualAccount.user_id == current_user.id,
            VirtualAccount.is_active.is_(True)
        )
    )

    if account is None or not account.account_number:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Create (and activate) your collection account first"
        )

    number = account.account_number

    result = mock_payment_provider.simulate_pay_in(
        number, data.amount, db=db, reference=data.reference
    )

    if result["outcome"] in ("duplicate", "ignored"):
        # A replayed reference: the first delivery already moved the money.
        raise HTTPException(status.HTTP_409_CONFLICT, "Duplicate pay-in")

    # Release the connection before background work opens its own session.
    db.close()

    background_tasks.add_task(dispatch_transfers_job)

    return {
        "message": "Simulated pay-in processed through the real engine",
        "processing_status": result["outcome"],
        "reference": result["reference"],
        "amount": data.amount,
    }


@router.get("/payouts")
def list_simulated_payouts(
    limit: int = 50,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Everything the simulated bank was asked to pay out."""
    _require_mock_payments()
    return mock_payment_provider.list_payouts(
        min(max(limit, 1), 200), db=db
    )


@router.post("/transfers/outcome")
def simulate_transfer_result(
    data: SimulateTransfer,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Resolve a pending simulated payout as success or failed.

    Uses the same handler as a ``transfer.success`` / ``transfer.failed``
    webhook, so a failure posts exactly one refund and notifies the user.
    """
    _require_mock_payments()

    try:
        return mock_payment_provider.simulate_transfer_outcome(
            data.reference, data.outcome, db=db
        )
    except ValueError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error


@router.post("/kyc/verify-all")
def simulate_kyc_all_passed(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Only when ``KYC_PROVIDER=mock``: mark every KYC step verified.

    Shortcut for reviewers so tier 2 limits can be demonstrated without
    walking the NIN/BVN/liveness UI. With a real provider this 404s.
    """
    if settings.kyc_provider.lower() != "mock":
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "KYC simulation is disabled: a real KYC provider is configured."
        )

    from app.models.kyc import KYC

    record = db.scalar(select(KYC).where(KYC.user_id == current_user.id))

    if record is None:
        record = KYC(user_id=current_user.id)
        db.add(record)

    record.nin_status = record.bvn_status = "verified"
    record.liveness_status = record.face_match_status = "verified"
    record.overall_status = "verified"
    record.provider = "mock"
    db.commit()

    return {
        "message": "Simulated KYC: all steps verified",
        "overall_status": record.overall_status,
    }
