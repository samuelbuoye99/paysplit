import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.beneficiary import Beneficiary
from app.models.savings import Savings
from app.models.split_rule import SplitRule
from app.models.split_run import SplitRun
from app.models.transaction import Transaction
from app.models.user import User
from app.services import ledger_service as ledger
from app.services.limits_service import get_tier, remaining_daily_budget
from app.services.money import naira
from app.services.notification_service import notify
from app.services.split_math import RuleInput, SplitPlan, compute_split


class SplitBlocked(Exception):
    """The user is not allowed to disburse yet (KYC)."""


class SplitError(Exception):
    """The split cannot run (bad amount, etc.)."""


def _build_rule_inputs(db: Session, user: User):
    """Return (rule inputs, invalid-rule messages, rules by id)."""
    rules = db.scalars(
        select(SplitRule)
        .where(SplitRule.user_id == user.id, SplitRule.is_active.is_(True))
        .order_by(SplitRule.priority, SplitRule.created_at)
    ).all()

    inputs: list[RuleInput] = []
    invalid: list[str] = []
    by_id: dict[str, SplitRule] = {}

    for index, rule in enumerate(rules):
        if rule.beneficiary_id is not None:
            beneficiary = db.get(Beneficiary, rule.beneficiary_id)

            if (
                beneficiary is None
                or beneficiary.user_id != user.id
                or not beneficiary.is_active
                or not beneficiary.recipient_code
            ):
                invalid.append(f"{rule.name}: beneficiary unavailable")
                continue

            kind, cap = "beneficiary", None

        elif rule.savings_id is not None:
            savings = db.get(Savings, rule.savings_id)

            if (
                savings is None
                or savings.user_id != user.id
                or savings.status != "active"
            ):
                invalid.append(f"{rule.name}: savings goal unavailable")
                continue

            kind = "savings"
            cap = savings.target_amount - savings.current_amount

        else:
            invalid.append(f"{rule.name}: no destination")
            continue

        key = str(rule.id)
        by_id[key] = rule
        inputs.append(
            RuleInput(
                id=key,
                name=rule.name,
                kind=kind,
                allocation_type=rule.allocation_type,
                amount=rule.amount,
                priority=rule.priority,
                order=index,
                cap=cap
            )
        )

    return inputs, invalid, by_id


def preview_split(db: Session, user: User, amount: int | None = None) -> dict:
    """Dry run: what would happen, without writing anything.

    An explicit ``amount`` is hypothetical ("what if 600,000 arrived?"), so it
    is not capped by today's collection balance; omitting it previews the
    balance actually waiting to be split.
    """
    available = ledger.balance(db, user.id, ledger.COLLECTION)
    total = available if amount is None else amount

    if total < 0:
        raise SplitError("Amount cannot be negative")

    inputs, invalid, by_id = _build_rule_inputs(db, user)
    plan = compute_split(
        total,
        inputs,
        beneficiary_budget=remaining_daily_budget(db, user)
    )

    return {
        "total_amount": plan.total,
        "allocated_amount": plan.allocated,
        "retained_amount": plan.retained,
        "allocations": [
            {
                "rule_id": item.rule_id,
                "rule_name": by_id[item.rule_id].name,
                "amount": item.amount
            }
            for item in plan.allocations
        ],
        "skipped": [item.reason for item in plan.skipped] + invalid,
        "tier": get_tier(db, user)
    }


def run_split(
    db: Session,
    user: User,
    *,
    cycle_key: str,
    trigger: str,
    amount: int | None = None
) -> SplitRun | None:
    """Run the split for one pay cycle. Safe to call twice: the same
    (user, cycle_key) always returns the same run and never pays twice.

    The caller commits. Money movement to beneficiaries is NOT done here:
    transfers are created as 'pending' and sent after commit by
    payout_service.dispatch_pending_transfers.
    """
    # Serialise concurrent runs for the same user.
    db.execute(
        select(User.id).where(User.id == user.id).with_for_update()
    )

    existing = db.scalar(
        select(SplitRun).where(
            SplitRun.user_id == user.id,
            SplitRun.cycle_key == cycle_key
        )
    )

    if existing:
        return existing

    if get_tier(db, user) == 0:
        raise SplitBlocked(
            "Complete identity verification before funds can be disbursed"
        )

    available = ledger.balance(db, user.id, ledger.COLLECTION)
    total = available if amount is None else amount

    if total <= 0:
        return None

    if total > available:
        raise SplitError("Amount exceeds collection balance")

    inputs, invalid, by_id = _build_rule_inputs(db, user)
    plan: SplitPlan = compute_split(
        total,
        inputs,
        beneficiary_budget=remaining_daily_budget(db, user)
    )

    issues = [item.reason for item in plan.skipped] + invalid

    run = SplitRun(
        id=uuid.uuid4(),
        user_id=user.id,
        cycle_key=cycle_key,
        trigger=trigger,
        status="completed_with_issues" if issues else "completed",
        total_amount=plan.total,
        allocated_amount=plan.allocated,
        retained_amount=plan.retained,
        notes="; ".join(issues)[:1000] if issues else None
    )

    try:
        with db.begin_nested():
            db.add(run)
            db.flush()

    except IntegrityError:
        # Another worker created this cycle first.
        return db.scalar(
            select(SplitRun).where(
                SplitRun.user_id == user.id,
                SplitRun.cycle_key == cycle_key
            )
        )

    for item in plan.allocations:
        rule = by_id[item.rule_id]
        suffix = rule.id.hex[:12]

        if rule.beneficiary_id is not None:
            beneficiary = db.get(Beneficiary, rule.beneficiary_id)

            tx = Transaction(
                id=uuid.uuid4(),
                user_id=user.id,
                split_rule_id=rule.id,
                beneficiary_id=rule.beneficiary_id,
                split_run_id=run.id,
                transaction_type="beneficiary_transfer",
                amount=item.amount,
                status="pending",
                # Deterministic: a retry can never create a second payment.
                reference=f"ps-{run.id.hex}-{suffix}",
                description=(
                    f"{rule.name}: transfer to {beneficiary.account_name}"
                )
            )
            db.add(tx)
            db.flush()

            ledger.post(
                db,
                transaction_id=tx.id,
                user_id=user.id,
                debit=ledger.COLLECTION,
                credit=ledger.EXTERNAL,
                amount=item.amount,
                description=tx.description
            )

        else:
            savings = db.get(Savings, rule.savings_id)

            tx = Transaction(
                id=uuid.uuid4(),
                user_id=user.id,
                split_rule_id=rule.id,
                savings_id=savings.id,
                split_run_id=run.id,
                transaction_type="savings_deposit",
                amount=item.amount,
                status="successful",
                reference=f"ps-{run.id.hex}-{suffix}",
                description=f"{rule.name}: saved to {savings.name}"
            )
            db.add(tx)
            db.flush()

            ledger.post(
                db,
                transaction_id=tx.id,
                user_id=user.id,
                debit=ledger.COLLECTION,
                credit=ledger.savings_account(savings.id),
                amount=item.amount,
                description=tx.description
            )

            savings.current_amount += item.amount

            if savings.current_amount >= savings.target_amount:
                savings.status = "completed"

    if plan.retained > 0:
        tx = Transaction(
            id=uuid.uuid4(),
            user_id=user.id,
            split_run_id=run.id,
            transaction_type="split_allocation",
            amount=plan.retained,
            status="successful",
            reference=f"ps-{run.id.hex}-retained",
            description="Unallocated balance kept in your account"
        )
        db.add(tx)
        db.flush()

        ledger.post(
            db,
            transaction_id=tx.id,
            user_id=user.id,
            debit=ledger.COLLECTION,
            credit=ledger.AVAILABLE,
            amount=plan.retained,
            description=tx.description
        )

    message = (
        f"Your split of {naira(plan.total)} is complete. "
        f"{naira(plan.allocated)} was allocated and "
        f"{naira(plan.retained)} was kept."
    )

    if issues:
        message += " Some rules were skipped: " + "; ".join(issues)

    notify(db, user, "split_completed", "Salary split completed", message)

    db.flush()

    return run


def current_cycle_key(now: datetime) -> str:
    """Monthly cycle used by the scheduler, e.g. cycle:2026-12."""
    return f"cycle:{now:%Y-%m}"
