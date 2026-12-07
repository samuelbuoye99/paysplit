"""Offline stand-in for Paystack's transfer and virtual-account API.

Enabled only when ``PAYMENTS_PROVIDER=mock`` (or ``DVA_PROVIDER=mock``).

It returns the same payload shapes as the real Paystack endpoints, so the
payout engine, webhook handlers, ledger and reconciliation code all run
unchanged. Two behaviours are modelled on purpose, because they are the
risky ones in production:

* a transfer whose ``reference`` has already been paid is rejected with
  Paystack's duplicate-reference error (never pay twice);
* every transfer answers ``pending`` first and only moves to success/failed
  when a ``transfer.*`` webhook arrives (or a simulation is asked for), so
  the asynchronous path is exercised.

Payouts are recorded in the ``mock_payouts`` table so the demo can inspect
what "the bank" received. Nothing leaves the building.

See docs/SANDBOX_SIMULATION.md.
"""
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, String, select
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.services.paystack_client import PaystackAPIError

MOCK_BANKS = [
    {"name": "Mock Commercial Bank", "code": "999"},
    {"name": "Mock Microfinance Bank", "code": "998"},
    {"name": "Mock Digital Bank", "code": "997"},
]


class MockPayout(Base):
    """What the simulated bank received. Never money."""

    __tablename__ = "mock_payouts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    reference: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    recipient_code: Mapped[str] = mapped_column(String(100), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False
    )


@contextmanager
def _session(db=None):
    """Yield a session: the caller's when given, else a fresh one.

    Callers inside a request pass their session so the simulator writes in
    the same transaction; background jobs pass nothing and get their own.
    """
    if db is not None:
        yield db
        return

    # Local import: app.database builds the engine from settings at import
    # time, and this module is imported by tests before that is ready.
    from app.database import SessionLocal

    own = SessionLocal()

    try:
        yield own
    finally:
        # Release the connection (and any implicit transaction) promptly:
        # a pooled connection handed back mid-transaction breaks the next
        # user of the pool.
        own.rollback()
        own.close()


class MockPaystackClient:
    """Same interface as PaystackSyncClient, no network."""

    BASE_URL = "mock://paystack"

    def list_banks(self):
        return list(MOCK_BANKS)

    def resolve_account(self, account_number: str, bank_code: str, db=None):
        digits = str(account_number)

        if len(digits) != 10 or not digits.isdigit():
            raise PaystackAPIError("Could not resolve account name")

        name = "MOCK BENEFICIARY"

        with _session(db) as session:
            from app.models.beneficiary import Beneficiary

            known = session.scalar(
                select(Beneficiary)
                .where(Beneficiary.account_number == digits)
                .order_by(Beneficiary.created_at)
            )
            if known is not None:
                name = known.account_name

        return {
            "account_number": digits,
            "account_name": f"{name} {bank_code}",
            "bank_code": bank_code,
        }

    def create_recipient(
        self, name: str, account_number: str, bank_code: str, db=None
    ):
        return {
            "recipient_code": f"RCP_mock_{bank_code}_{account_number}",
            "details": {"account_name": name, "account_number": account_number},
        }

    def initiate_transfer(
        self,
        *,
        amount: int,
        recipient_code: str,
        reference: str,
        reason: str,
        db=None
    ):
        with _session(db) as session:
            if session.scalar(
                select(MockPayout.id).where(MockPayout.reference == reference)
            ):
                # Exactly what Paystack answers for a reused reference.
                raise PaystackAPIError(
                    "Duplicate transaction reference", 400
                )

            payout = MockPayout(
                reference=reference,
                recipient_code=recipient_code,
                amount=amount,
                status="pending",
            )
            session.add(payout)
            session.commit()
            transfer_code = f"TRF_mock_{payout.id.hex[:12]}"

        return {
            "status": "pending",
            "transfer_code": transfer_code,
            "reference": reference,
            "amount": amount,
        }

    def verify_transfer(self, reference: str, db=None):
        with _session(db) as session:
            payout = session.scalar(
                select(MockPayout).where(MockPayout.reference == reference)
            )

        if payout is None:
            raise PaystackAPIError("Transfer not found", 404)

        return {
            "status": payout.status,
            "reference": payout.reference,
            "transfer_code": f"TRF_mock_{payout.id.hex[:12]}",
            "amount": payout.amount,
        }


# ---------------------------------------------------------------------------
# Simulation helpers (demo + tests). Guarded by the provider setting in the
# route layer, so they can never be reached with real money configured.
# ---------------------------------------------------------------------------

def simulate_pay_in(
    account_number: str, amount: int, db=None, reference: str | None = None
) -> dict:
    """Send a signed-equivalent ``charge.success`` through the real handler.

    Goes through ``payment_events`` exactly as a webhook does (deposit ->
    ledger -> split -> transfers), so the demo path and the webhook path
    cannot drift apart.
    """
    from app.services import notification_service
    from app.services.payment_events import _handle_pay_in

    reference = reference or f"MOCKPAY_{uuid.uuid4().hex[:12]}"

    payload = {
        "reference": reference,
        "amount": amount,
        "currency": "NGN",
        "status": "success",
        "channel": "dedicated_nuban",
        "customer": {},
        "authorization": {"receiver_bank_account_number": account_number},
    }

    with _session(db) as session:
        outcome = _handle_pay_in(session, payload)
        session.commit()
        notification_service.flush_outbox(session)

    return {"outcome": outcome, "reference": reference}


def simulate_transfer_outcome(reference: str, outcome: str, db=None) -> dict:
    """Mark a simulated payout successful or failed, through the real
    ``transfer.*`` handling path."""
    from app.services import notification_service
    from app.services.payment_events import _handle_transfer_event

    if outcome not in {"success", "failed"}:
        raise ValueError("outcome must be success or failed")

    with _session(db) as session:
        payout = session.scalar(
            select(MockPayout).where(MockPayout.reference == reference)
        )

        if payout is None:
            raise ValueError("No simulated transfer with that reference")

        payout.status = "success" if outcome == "success" else "failed"

        result = _handle_transfer_event(
            session, f"transfer.{outcome}", {"reference": reference}
        )
        session.commit()
        notification_service.flush_outbox(session)

    return {"outcome": result, "reference": reference}


def list_payouts(limit: int = 50, db=None) -> list[dict]:
    with _session(db) as session:
        rows = session.scalars(
            select(MockPayout).order_by(MockPayout.created_at.desc()).limit(limit)
        ).all()

        return [
            {
                "reference": row.reference,
                "amount": row.amount,
                "status": row.status,
                "created_at": row.created_at,
            }
            for row in rows
        ]


def pending_references(db=None) -> list[str]:
    with _session(db) as session:
        return list(
            session.scalars(
                select(MockPayout.reference).where(MockPayout.status == "pending")
            ).all()
        )
