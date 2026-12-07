from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.ownership import get_owned_or_404
from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.savings import Savings
from app.models.split_rule import SplitRule
from app.models.user import User
from app.schemas.split_rule import SplitRuleCreate, SplitRuleResponse, SplitRuleUpdate
from app.services.audit_service import audit

router = APIRouter(prefix="/api/v1/split-rules", tags=["Split rules"])


def _percentage_total(db: Session, user_id, exclude_id=None) -> int:
    query = select(func.coalesce(func.sum(SplitRule.amount), 0)).where(
        SplitRule.user_id == user_id,
        SplitRule.is_active.is_(True),
        SplitRule.allocation_type == "percentage"
    )

    if exclude_id is not None:
        query = query.where(SplitRule.id != exclude_id)

    return int(db.scalar(query) or 0)


def _check_percentages(db, user_id, allocation_type, amount, is_active, exclude_id=None):
    if allocation_type != "percentage" or not is_active:
        return

    if _percentage_total(db, user_id, exclude_id) + amount > 10_000:
        raise HTTPException(
            status_code=422,
            detail="Active percentage rules cannot add up to more than 100%"
        )


@router.post("", response_model=SplitRuleResponse, status_code=status.HTTP_201_CREATED)
def create_rule(
    data: SplitRuleCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    if data.beneficiary_id is not None:
        beneficiary = get_owned_or_404(
            db, Beneficiary, data.beneficiary_id, current_user, "Beneficiary"
        )
        if not beneficiary.is_active:
            raise HTTPException(
                status_code=422,
                detail="Beneficiary is inactive"
            )
    else:
        savings = get_owned_or_404(
            db, Savings, data.savings_id, current_user, "Savings goal"
        )
        if savings.status != "active":
            raise HTTPException(
                status_code=422,
                detail="Savings goal is not active"
            )

    _check_percentages(
        db, current_user.id, data.allocation_type, data.amount, True
    )

    rule = SplitRule(
        user_id=current_user.id,
        beneficiary_id=data.beneficiary_id,
        savings_id=data.savings_id,
        name=data.name.strip(),
        allocation_type=data.allocation_type,
        amount=data.amount,
        priority=data.priority
    )
    db.add(rule)

    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a rule with this name"
        ) from error

    audit(
        db, "split_rule.created", user_id=current_user.id,
        entity_type="split_rule", entity_id=rule.id, request=request,
        allocation_type=data.allocation_type, amount=data.amount
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.get("", response_model=list[SplitRuleResponse])
def list_rules(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return db.scalars(
        select(SplitRule)
        .where(SplitRule.user_id == current_user.id)
        .order_by(SplitRule.priority, SplitRule.created_at)
    ).all()


@router.get("/{rule_id}", response_model=SplitRuleResponse)
def get_rule(
    rule_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_owned_or_404(db, SplitRule, rule_id, current_user, "Split rule")


@router.patch("/{rule_id}", response_model=SplitRuleResponse)
def update_rule(
    rule_id: UUID,
    data: SplitRuleUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    rule = get_owned_or_404(db, SplitRule, rule_id, current_user, "Split rule")
    changes = data.model_dump(exclude_unset=True, exclude_none=True)

    new_type = changes.get("allocation_type", rule.allocation_type)
    new_amount = changes.get("amount", rule.amount)
    new_active = changes.get("is_active", rule.is_active)

    if new_type == "percentage" and new_amount > 10_000:
        raise HTTPException(
            status_code=422,
            detail="Percentage cannot exceed 100%"
        )

    _check_percentages(
        db, current_user.id, new_type, new_amount, new_active, exclude_id=rule.id
    )

    for field, value in changes.items():
        setattr(rule, field, value.strip() if field == "name" else value)

    try:
        db.flush()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have a rule with this name"
        ) from error

    audit(
        db, "split_rule.updated", user_id=current_user.id,
        entity_type="split_rule", entity_id=rule.id, request=request
    )
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rule(
    rule_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    rule = get_owned_or_404(db, SplitRule, rule_id, current_user, "Split rule")
    audit(
        db, "split_rule.deleted", user_id=current_user.id,
        entity_type="split_rule", entity_id=rule.id, request=request
    )
    db.delete(rule)
    db.commit()
