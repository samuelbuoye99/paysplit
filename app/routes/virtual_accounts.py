from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.virtual_account import VirtualAccount
from app.schemas.virtual_account import VirtualAccountResponse
from app.database import get_db
from app.models.user import User
from app.core.dependencies import get_current_user
from app.schemas.virtual_account import VirtualAccountRequest
from app.services.virtual_account_service import (
    create_virtual_account
)
from app.services.paystack_client import PaystackAPIError
from app.config import settings
from app.services.mock_dva_provider import simulate_mock_assignment


router = APIRouter(
    prefix="/api/v1/virtual-accounts",
    tags=["Virtual Accounts"]
)


@router.post("/create", status_code=status.HTTP_202_ACCEPTED)
async def create_my_virtual_account(
    request: VirtualAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        return await create_virtual_account(
            db=db,
            user=current_user,
            request=request
        )

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        )

    except PaystackAPIError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "message": "Paystack account assignment failed",
                "provider_message": str(error),
                "provider_status_code": error.status_code
            }
        )

@router.get("/me", response_model=VirtualAccountResponse)
def get_my_virtual_account(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    account = db.scalar(
        select(VirtualAccount).where(
            VirtualAccount.user_id == current_user.id,
            VirtualAccount.provider == settings.dva_provider.lower()
        )
    )

    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No virtual account request found"
        )

    return account

@router.post("/simulate/{outcome}")
def simulate_virtual_account(
    outcome: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if settings.dva_provider.lower() != "mock":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Simulation is only available in mock mode"
        )

    if outcome not in {"success", "failure"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Outcome must be success or failure"
        )

    account = db.scalar(
        select(VirtualAccount).where(
            VirtualAccount.user_id == current_user.id,
            VirtualAccount.provider == "mock"
        )
    )

    if not account:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No mock virtual account request found"
        )

    try:
        result = simulate_mock_assignment(
            db=db,
            account=account,
            user=current_user,
            outcome=outcome
        )

        db.commit()
        db.refresh(account)

        return result

    except ValueError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        )

    except Exception:
        db.rollback()
        raise