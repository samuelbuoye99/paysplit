import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.services import jobs

logger = logging.getLogger("paysplit.scheduler")

_scheduler: BackgroundScheduler | None = None


def start_scheduler() -> None:
    global _scheduler

    if _scheduler is not None:
        return

    scheduler = BackgroundScheduler(timezone="UTC")

    # Pay cycle sweep: daily at 06:00 UTC (the cycle key is monthly, so a
    # given user is split at most once per month by this job).
    scheduler.add_job(
        jobs.run_scheduled_splits, "cron", hour=6, minute=0,
        id="scheduled_splits", max_instances=1, coalesce=True
    )
    scheduler.add_job(
        jobs.dispatch_transfers_job, "interval", minutes=2,
        id="dispatch_transfers", max_instances=1, coalesce=True
    )
    scheduler.add_job(
        jobs.reconcile_transfers_job, "interval", minutes=5,
        id="reconcile_transfers", max_instances=1, coalesce=True
    )

    scheduler.start()
    _scheduler = scheduler
    logger.info("Scheduler started")


def stop_scheduler() -> None:
    global _scheduler

    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
