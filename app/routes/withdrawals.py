from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database import get_db
from app.models.user import User
from app.schemas.savings import WithdrawalCreate
from app.schemas.transaction import TransactionResponse
from app.services.audit_service import audit
from app.services.jobs import dispatch_transfers_job
from app.services.notification_service import clear_outbox, flush_outbox
from app.services.withdrawal_service import WithdrawalError, request_withdrawal

router = APIRouter(prefix="/api/v1/withdrawals", tags=["Withdrawals"])


@router.post(
    "",
    response_model=TransactionResponse,
    status_code=status.HTTP_202_ACCEPTED
)
def create_withdrawal(
    data: WithdrawalCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Move money from your retained balance or a savings goal to your bank.

    The debit is posted immediately and the payout is attempted after the
    commit. If the bank rejects it, the money is returned to the same place
    automatically and you are notified. Withdrawals count towards your daily
    KYC transfer limit.
    """
    try:
        tx = request_withdrawal(
            db,
            current_user,
            amount=data.amount,
            destination_beneficiary_id=data.destination_beneficiary_id,
            savings_id=data.savings_id
        )
        audit(
            db, "withdrawal.created", user_id=current_user.id,
            entity_type="transaction", entity_id=tx.id, request=request,
            amount=tx.amount
        )
        db.commit()

    except WithdrawalError as error:
        db.rollback()
        clear_outbox(db)
        raise HTTPException(422, str(error)) from error

    flush_outbox(db)

    db.refresh(tx)
    response = TransactionResponse.model_validate(tx)
    db.rollback()

    background_tasks.add_task(dispatch_transfers_job)
    return response
