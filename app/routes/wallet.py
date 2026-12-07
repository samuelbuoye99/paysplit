import csv
import io
from datetime import date, datetime, time, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.ownership import get_owned_or_404
from app.database import get_db
from app.models.beneficiary import Beneficiary
from app.models.ledger import LedgerEntry
from app.models.savings import Savings
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.ledger import LedgerEntryResponse
from app.schemas.transaction import TransactionResponse
from app.services import ledger_service as ledger
from app.services.limits_service import (
    daily_limit,
    disbursed_today,
    get_tier
)
from app.services.money import naira

router = APIRouter(prefix="/api/v1", tags=["Balances, history and statements"])


@router.get("/wallet/balances")
def balances(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    accounts = ledger.balances_by_account(db, current_user.id)
    savings = db.scalars(
        select(Savings).where(Savings.user_id == current_user.id)
    ).all()

    savings_items = []
    reconciled = ledger.is_balanced(db, current_user.id)

    for goal in savings:
        in_ledger = accounts.get(ledger.savings_account(goal.id), 0)

        if in_ledger != goal.current_amount:
            reconciled = False

        savings_items.append({
            "id": goal.id,
            "name": goal.name,
            "current_amount": goal.current_amount,
            "target_amount": goal.target_amount,
            "status": goal.status
        })

    collection = accounts.get(ledger.COLLECTION, 0)
    available = accounts.get(ledger.AVAILABLE, 0)
    saved = sum(item["current_amount"] for item in savings_items)
    tier = get_tier(db, current_user)

    return {
        "currency": "NGN",
        "unit": "kobo",
        "collection_balance": collection,
        "available_balance": available,
        "savings_total": saved,
        "total_held": collection + available + saved,
        "savings": savings_items,
        "kyc_tier": tier,
        "daily_transfer_limit": daily_limit(tier),
        "transferred_today": disbursed_today(db, current_user),
        # True when debits == credits and savings match the ledger.
        "reconciled": reconciled
    }


@router.get("/transactions")
def list_transactions(
    type: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = 1,
    page_size: int = 20,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)

    base = select(Transaction).where(Transaction.user_id == current_user.id)

    if type:
        base = base.where(Transaction.transaction_type == type)
    if status_filter:
        base = base.where(Transaction.status == status_filter)
    if date_from:
        base = base.where(
            Transaction.created_at >= datetime.combine(date_from, time.min, timezone.utc)
        )
    if date_to:
        base = base.where(
            Transaction.created_at <= datetime.combine(date_to, time.max, timezone.utc)
        )

    total = db.scalar(select(func.count()).select_from(base.subquery()))

    items = db.scalars(
        base.order_by(Transaction.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    return {
        "items": [TransactionResponse.model_validate(t) for t in items],
        "total": total,
        "page": page,
        "page_size": page_size
    }


@router.get("/transactions/{transaction_id}", response_model=TransactionResponse)
def get_transaction(
    transaction_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    return get_owned_or_404(
        db, Transaction, transaction_id, current_user, "Transaction"
    )


@router.get("/transactions/{transaction_id}/receipt")
def receipt(
    transaction_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    tx = get_owned_or_404(
        db, Transaction, transaction_id, current_user, "Transaction"
    )

    beneficiary = None
    if tx.beneficiary_id:
        b = db.get(Beneficiary, tx.beneficiary_id)
        if b:
            beneficiary = {
                "name": b.account_name,
                "bank": b.bank_name,
                "account_number": f"******{b.account_number[-4:]}"
            }

    savings_name = None
    if tx.savings_id:
        goal = db.get(Savings, tx.savings_id)
        savings_name = goal.name if goal else None

    lines = db.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.transaction_id == tx.id)
        .order_by(LedgerEntry.entry_type)
    ).all()

    return {
        "receipt_number": tx.reference,
        "date": tx.created_at,
        "type": tx.transaction_type,
        "status": tx.status,
        "amount": tx.amount,
        "amount_formatted": naira(tx.amount),
        "currency": tx.currency,
        "description": tx.description,
        "provider_reference": tx.provider_reference,
        "beneficiary": beneficiary,
        "savings_goal": savings_name,
        "ledger_entries": [LedgerEntryResponse.model_validate(l) for l in lines]
    }


def _holdings_at(db: Session, user_id, before: datetime | None) -> int:
    """Money PaySplit holds for the user = minus the EXTERNAL balance."""
    entries = select(LedgerEntry).where(
        LedgerEntry.user_id == user_id,
        LedgerEntry.account_code == ledger.EXTERNAL
    )

    if before is not None:
        entries = entries.where(LedgerEntry.created_at < before)

    total = 0
    for entry in db.scalars(entries):
        total += entry.amount if entry.entry_type == "credit" else -entry.amount

    return -total


@router.get("/statements")
def statement(
    date_from: date,
    date_to: date,
    format: str = "json",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Account statement. opening + money in - money out = closing, always."""
    if date_to < date_from:
        raise HTTPException(
            422, "date_to is before date_from"
        )

    start = datetime.combine(date_from, time.min, timezone.utc)
    end = datetime.combine(date_to, time.max, timezone.utc)

    opening = _holdings_at(db, current_user.id, start)

    rows = db.execute(
        select(LedgerEntry, Transaction)
        .join(Transaction, Transaction.id == LedgerEntry.transaction_id)
        .where(
            LedgerEntry.user_id == current_user.id,
            LedgerEntry.account_code == ledger.EXTERNAL,
            LedgerEntry.created_at >= start,
            LedgerEntry.created_at <= end
        )
        .order_by(LedgerEntry.created_at)
    ).all()

    running = opening
    lines = []
    money_in = money_out = 0

    for entry, tx in rows:
        inflow = entry.amount if entry.entry_type == "debit" else 0
        outflow = entry.amount if entry.entry_type == "credit" else 0
        running += inflow - outflow
        money_in += inflow
        money_out += outflow

        lines.append({
            "date": entry.created_at,
            "reference": tx.reference,
            "type": tx.transaction_type,
            "description": entry.description or tx.description,
            "money_in": inflow,
            "money_out": outflow,
            "balance": running
        })

    result = {
        "currency": "NGN",
        "unit": "kobo",
        "from": date_from,
        "to": date_to,
        "opening_balance": opening,
        "total_money_in": money_in,
        "total_money_out": money_out,
        "closing_balance": running,
        "lines": lines
    }

    if format == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            ["date", "reference", "type", "description",
             "money_in_kobo", "money_out_kobo", "balance_kobo"]
        )
        for line in lines:
            writer.writerow([
                line["date"].isoformat(), line["reference"], line["type"],
                line["description"], line["money_in"], line["money_out"],
                line["balance"]
            ])
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv",
            headers={
                "Content-Disposition":
                    f'attachment; filename="statement-{date_from}-{date_to}.csv"'
            }
        )

    return result
