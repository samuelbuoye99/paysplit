from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.ownership import get_owned_or_404
from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule
from app.models.user import User
from app.schemas.beneficiary import (
    BeneficiaryCreate,
    BeneficiaryResponse,
    BeneficiaryUpdate,
)
from app.services import paystack_sync
from app.services.audit_service import audit
from app.services.paystack_client import PaystackAPIError

router = APIRouter(prefix="/api/v1", tags=["Beneficiaries"])


def _provider_error(error: PaystackAPIError, action: str):
    code = (
        422
        if error.status_code and error.status_code < 500
        else status.HTTP_502_BAD_GATEWAY
    )
    return HTTPException(status_code=code, detail=f"{action}: {error}")


@router.get("/banks")
def list_banks(current_user: User = Depends(get_current_user)):
    try:
        banks = paystack_sync.get_paystack().list_banks()
    except PaystackAPIError as error:
        raise _provider_error(error, "Could not load banks") from error

    return [{"name": b["name"], "code": b["code"]} for b in banks]


@router.post(
    "/beneficiaries",
    response_model=BeneficiaryResponse,
    status_code=status.HTTP_201_CREATED
)
def create_beneficiary(
    data: BeneficiaryCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    existing = db.scalar(
        select(Beneficiary).where(
            Beneficiary.user_id == current_user.id,
            Beneficiary.account_number == data.account_number,
            Beneficiary.bank_code == data.bank_code
        )
    )

    if existing and existing.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This beneficiary already exists"
        )

    client = paystack_sync.get_paystack()

    try:
        resolved = client.resolve_account(
            data.account_number, data.bank_code, db=db
        )
        account_name = resolved["account_name"]
        recipient = client.create_recipient(
            account_name, data.account_number, data.bank_code, db=db
        )
    except PaystackAPIError as error:
        raise _provider_error(
            error, "Could not verify the bank account"
        ) from error

    bank_name = data.bank_code

    try:
        for bank in client.list_banks():
            if bank.get("code") == data.bank_code:
                bank_name = bank["name"]
                break
    except PaystackAPIError:
        pass

    if existing:
        beneficiary = existing
        beneficiary.is_active = True
    else:
        beneficiary = Beneficiary(
            user_id=current_user.id,
            account_number=data.account_number,
            bank_code=data.bank_code
        )
        db.add(beneficiary)

    beneficiary.account_name = account_name
    beneficiary.bank_name = bank_name[:100]
    beneficiary.recipient_code = recipient["recipient_code"]
    beneficiary.is_verified = True

    db.flush()
    audit(
        db, "beneficiary.created", user_id=current_user.id,
        entity_type="beneficiary", entity_id=beneficiary.id, request=request
    )
    db.commit()
    db.refresh(beneficiary)

    return beneficiary


@router.get("/beneficiaries", response_model=list[BeneficiaryResponse])
def list_beneficiaries(
    include_inactive: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    query = select(Beneficiary).where(Beneficiary.user_id == current_user.id)

    if not include_inactive:
        query = query.where(Beneficiary.is_active.is_(True))

    return db.scalars(query.order_by(Beneficiary.created_at)).all()


@router.get("/beneficiaries/{beneficiary_id}", response_model=BeneficiaryResponse)
def get_beneficiary(
    beneficiary_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_owned_or_404(
        db, Beneficiary, beneficiary_id, current_user, "Beneficiary"
    )


@router.patch("/beneficiaries/{beneficiary_id}", response_model=BeneficiaryResponse)
def update_beneficiary(
    beneficiary_id: UUID,
    data: BeneficiaryUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    beneficiary = get_owned_or_404(
        db, Beneficiary, beneficiary_id, current_user, "Beneficiary"
    )
    beneficiary.is_active = data.is_active

    if not data.is_active:
        _deactivate_rules(db, beneficiary.id)

    audit(
        db, "beneficiary.updated", user_id=current_user.id,
        entity_type="beneficiary", entity_id=beneficiary.id,
        request=request, is_active=data.is_active
    )
    db.commit()
    db.refresh(beneficiary)
    return beneficiary


def _deactivate_rules(db: Session, beneficiary_id) -> None:
    for rule in db.scalars(
        select(SplitRule).where(SplitRule.beneficiary_id == beneficiary_id)
    ):
        rule.is_active = False


@router.delete("/beneficiaries/{beneficiary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_beneficiary(
    beneficiary_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Soft delete: history keeps pointing at the beneficiary, and any
    split rules that pay them are switched off."""
    beneficiary = get_owned_or_404(
        db, Beneficiary, beneficiary_id, current_user, "Beneficiary"
    )
    beneficiary.is_active = False
    _deactivate_rules(db, beneficiary.id)

    audit(
        db, "beneficiary.deleted", user_id=current_user.id,
        entity_type="beneficiary", entity_id=beneficiary.id, request=request
    )
    db.commit()
