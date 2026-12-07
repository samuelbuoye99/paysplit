from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import settings
from app.routes.auth import router as auth_router
from app.routes.beneficiaries import router as beneficiaries_router
from app.routes.internal import router as internal_router
from app.routes.kyc import router as kyc_router
from app.routes.notifications import router as notifications_router
from app.routes.savings import router as savings_router
from app.routes.split_rules import router as split_rules_router
from app.routes.splits import router as splits_router
from app.routes.virtual_accounts import router as virtual_accounts_router
from app.routes.wallet import router as wallet_router
from app.routes.webhooks import router as webhooks_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.enable_scheduler:
        from app.services.scheduler import start_scheduler, stop_scheduler

        start_scheduler()
        yield
        stop_scheduler()
    else:
        yield


app = FastAPI(
    title="PaySplit API",
    description=(
        "Backend API for automatic salary splitting and payments.\n\n"
        "All money amounts are integers in **kobo** (100 kobo = 1 NGN). "
        "Percentages are **basis points** (1000 = 10%)."
    ),
    version="1.0.0",
    lifespan=lifespan
)


@app.get("/health", tags=["Health"])
def health_check():
    return {
        "status": "healthy",
        "message": "PaySplit API is running successfully"
    }


app.include_router(auth_router)
app.include_router(kyc_router)
app.include_router(virtual_accounts_router)
app.include_router(beneficiaries_router)
app.include_router(savings_router)
app.include_router(split_rules_router)
app.include_router(splits_router)
app.include_router(wallet_router)
app.include_router(notifications_router)
app.include_router(webhooks_router)
app.include_router(internal_router)
