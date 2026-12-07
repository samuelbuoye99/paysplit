import hmac

from fastapi import APIRouter, Header, HTTPException, status

from app.config import settings
from app.services.jobs import run_all_jobs

router = APIRouter(prefix="/api/v1/internal", tags=["Internal"])


@router.post("/run-jobs", include_in_schema=True)
def run_jobs(x_internal_key: str = Header(default="")):
    """Trigger the pay-cycle sweep, transfer dispatch and reconciliation.

    For a free cron service (cron-job.org, GitHub Actions) when the host
    sleeps and the in-process scheduler cannot be relied on. Safe to call
    as often as you like: nothing can run twice.
    """
    key = settings.internal_job_key

    if (
        key is None
        or not key.get_secret_value()
        or not hmac.compare_digest(x_internal_key, key.get_secret_value())
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid key")

    return run_all_jobs()
