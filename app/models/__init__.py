"""Import every model so ``Base.metadata`` knows all tables.

Alembic's ``env.py`` imports this module; autogenerate and ``alembic check``
depend on it, so a new model must be added here as well as in its own file.
"""
from app.models.audit_log import AuditLog
from app.models.beneficiary import Beneficiary
from app.models.idempotency import IdempotencyKey
from app.models.kyc import KYC
from app.models.ledger import LedgerEntry
from app.models.notification import Notification
from app.models.password_reset import PasswordResetToken
from app.models.savings import Savings
from app.models.split_rule import SplitRule
from app.models.split_run import SplitRun
from app.models.transaction import Transaction
from app.models.user import User
from app.models.virtual_account import VirtualAccount
from app.models.webhook_event import WebhookEvent

# Sandbox simulator payouts (only used when PAYMENTS_PROVIDER=mock).
from app.services.mock_payment_provider import MockPayout

__all__ = [
    "AuditLog",
    "Beneficiary",
    "IdempotencyKey",
    "KYC",
    "LedgerEntry",
    "Notification",
    "PasswordResetToken",
    "Savings",
    "SplitRule",
    "SplitRun",
    "Transaction",
    "User",
    "VirtualAccount",
    "WebhookEvent",
    "MockPayout",
]
