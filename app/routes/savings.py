from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.ownership import get_owned_or_404
from app.database import get_db
from app.models.savings import Savings
from app.models.split_rule import SplitRule
from app.models.user import User
from app.schemas.savings import SavingsCreate, SavingsResponse, SavingsUpdate
from app.services.audit_service import audit

router = APIRouter(prefix="/api/v1/savings", tags=["Savings"])


@router.post("", response_model=SavingsResponse, status_code=status.HTTP_201_CREATED)
def create_savings(
    data: SavingsCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    savings = Savings(
        user_id=current_user.id,
        name=data.name.strip(),
        target_amount=data.target_amount,
        target_date=data.target_date
    )
    db.add(savings)
    db.flush()
    audit(
        db, "savings.created", user_id=current_user.id,
        entity_type="savings", entity_id=savings.id, request=request
    )
    db.commit()
    db.refresh(savings)
    return savings


@router.get("", response_model=list[SavingsResponse])
def list_savings(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return db.scalars(
        select(Savings)
        .where(Savings.user_id == current_user.id)
        .order_by(Savings.created_at)
    ).all()


@router.get("/{savings_id}", response_model=SavingsResponse)
def get_savings(
    savings_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_owned_or_404(db, Savings, savings_id, current_user, "Savings goal")


@router.patch("/{savings_id}", response_model=SavingsResponse)
def update_savings(
    savings_id: UUID,
    data: SavingsUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    savings = get_owned_or_404(db, Savings, savings_id, current_user, "Savings goal")
    changes = data.model_dump(exclude_unset=True)

    if "name" in changes and changes["name"]:
        savings.name = changes["name"].strip()

    if "target_date" in changes:
        savings.target_date = changes["target_date"]

    if changes.get("target_amount") is not None:
        if changes["target_amount"] < savings.current_amount:
            raise HTTPException(
                status_code=422,
                detail="Target cannot be less than the amount already saved"
            )
        savings.target_amount = changes["target_amount"]
        savings.status = (
            "completed"
            if savings.current_amount >= savings.target_amount
            else "active"
        )

    audit(
        db, "savings.updated", user_id=current_user.id,
        entity_type="savings", entity_id=savings.id, request=request
    )
    db.commit()
    db.refresh(savings)
    return savings


@router.delete("/{savings_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_savings(
    savings_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    savings = get_owned_or_404(db, Savings, savings_id, current_user, "Savings goal")

    if savings.current_amount > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This savings goal holds money and cannot be deleted"
        )

    for rule in db.scalars(
        select(SplitRule).where(SplitRule.savings_id == savings.id)
    ):
        db.delete(rule)

    audit(
        db, "savings.deleted", user_id=current_user.id,
        entity_type="savings", entity_id=savings.id, request=request
    )
    db.delete(savings)
    db.commit()
