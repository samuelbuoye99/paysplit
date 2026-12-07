"""Background jobs: run by APScheduler and by the protected cron endpoint."""
import logging
from datetime import datetime, timezone

from sqlalchemy import select

from app.database import SessionLocal
from app.models.user import User
from app.services import ledger_service as ledger
from app.services.notification_service import clear_outbox, flush_outbox
from app.services.payout_service import (
    dispatch_pending_transfers,
    reconcile_processing_transfers
)
from app.services.split_service import (
    SplitBlocked,
    SplitError,
    current_cycle_key,
    run_split
)

logger = logging.getLogger("paysplit.jobs")


def dispatch_transfers_job() -> int:
    with SessionLocal() as db:
        count = dispatch_pending_transfers(db)
        flush_outbox(db)
        return count


def reconcile_transfers_job() -> int:
    with SessionLocal() as db:
        count = reconcile_processing_transfers(db)
        flush_outbox(db)
        return count


def run_scheduled_splits(session_factory=None, now=None) -> dict:
    """Pay-cycle job: split any money still waiting in a collection account.

    Deposits normally split the moment they arrive. This sweeps up
    anything left (for example money that arrived before verification or
    before rules existed). The unique (user, cycle_key) constraint means
    two workers, or a second call in the same cycle, can never double-run.
    """
    factory = session_factory or SessionLocal
    now = now or datetime.now(timezone.utc)
    cycle_key = current_cycle_key(now)

    summary = {"cycle": cycle_key, "processed": 0, "blocked": 0, "errors": 0}

    with factory() as db:
        user_ids = db.scalars(
            select(User.id).where(User.is_active.is_(True))
        ).all()

    for user_id in user_ids:
        with factory() as db:
            try:
                user = db.get(User, user_id)

                if ledger.balance(db, user.id, ledger.COLLECTION) <= 0:
                    continue

                run = run_split(
                    db, user, cycle_key=cycle_key, trigger="scheduled"
                )
                db.commit()
                flush_outbox(db)

                if run is not None:
                    summary["processed"] += 1

            except SplitBlocked:
                db.rollback()
                clear_outbox(db)
                summary["blocked"] += 1

            except SplitError:
                db.rollback()
                clear_outbox(db)
                summary["errors"] += 1

            except Exception:
                db.rollback()
                clear_outbox(db)
                summary["errors"] += 1
                logger.exception("Scheduled split failed for %s", user_id)

    return summary


def run_all_jobs() -> dict:
    return {
        "splits": run_scheduled_splits(),
        "dispatched": dispatch_transfers_job(),
        "reconciled": reconcile_transfers_job(),
    }
