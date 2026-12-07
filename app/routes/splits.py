from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Request,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.ownership import get_owned_or_404
from app.database import get_db
from app.models.split_run import SplitRun
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.engine import ManualSplitRequest, SplitRunResponse
from app.schemas.transaction import TransactionResponse
from app.services.audit_service import audit
from app.services.jobs import dispatch_transfers_job
from app.services.notification_service import clear_outbox, flush_outbox
from app.services.split_service import (
    SplitBlocked,
    SplitError,
    preview_split,
    run_split,
)

router = APIRouter(prefix="/api/v1/splits", tags=["Splits"])


@router.post("/preview")
def preview(
    data: ManualSplitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Dry run: shows exactly what a split would do. Moves no money."""
    try:
        return preview_split(db, current_user, data.amount)
    except SplitError as error:
        raise HTTPException(422, str(error)) from error


@router.post("/run", response_model=SplitRunResponse)
def run_manually(
    data: ManualSplitRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    idempotency_key: str = Header(
        min_length=8,
        max_length=100,
        description="Unique per intended split. Re-sending the same key "
                    "returns the original run and never pays twice."
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    try:
        run = run_split(
            db,
            current_user,
            cycle_key=f"manual:{idempotency_key}",
            trigger="manual",
            amount=data.amount
        )

        if run is None:
            db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "There is no money waiting in your collection account"
            )

        audit(
            db, "split.manual_run", user_id=current_user.id,
            entity_type="split_run", entity_id=run.id, request=request,
            total=run.total_amount
        )
        db.commit()

    except SplitBlocked as error:
        db.rollback()
        clear_outbox(db)
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(error)) from error

    except SplitError as error:
        db.rollback()
        clear_outbox(db)
        raise HTTPException(422, str(error)) from error

    flush_outbox(db)

    # Read the result, then release the transaction before background
    # work starts, so no connection sits idle inside an open transaction.
    db.refresh(run)
    response = SplitRunResponse.model_validate(run)
    db.rollback()

    background_tasks.add_task(dispatch_transfers_job)
    return response


@router.get("")
def list_runs(
    page: int = 1,
    page_size: int = 20,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)

    base = select(SplitRun).where(SplitRun.user_id == current_user.id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))

    runs = db.scalars(
        base.order_by(SplitRun.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return {
        "items": [SplitRunResponse.model_validate(r) for r in runs],
        "total": total,
        "page": page,
        "page_size": page_size
    }


@router.get("/{run_id}")
def get_run(
    run_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    run = get_owned_or_404(db, SplitRun, run_id, current_user, "Split run")

    transactions = db.scalars(
        select(Transaction)
        .where(Transaction.split_run_id == run.id)
        .order_by(Transaction.created_at)
    ).all()

    return {
        "run": SplitRunResponse.model_validate(run),
        "transactions": [
            TransactionResponse.model_validate(t) for t in transactions
        ]
    }
