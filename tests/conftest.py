import hashlib
import hmac
import json
import os

os.environ.setdefault("DATABASE_URL", "postgresql://user:pass@localhost/test")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-test-secret-key-123")
os.environ.setdefault("BYTID_API_KEY", "test")
os.environ.setdefault("PAYSTACK_SECRET_KEY", "sk_test_secret")
os.environ.setdefault("ENVIRONMENT", "test")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models as _models  # noqa: F401  (register all tables)
from app.core.rate_limit import reset_rate_limits
from app.database import Base, get_db
from app.main import app as fastapi_app
from app.models.kyc import KYC
from app.models.virtual_account import VirtualAccount
from app.services import paystack_sync
from app.services.paystack_client import PaystackAPIError


class FakePaystack:
    """Stands in for Paystack so tests are offline and deterministic."""

    def __init__(self):
        self.transfers = {}
        self.initiate_calls = []
        self.network_error_once = False
        self.lost_response = False

    def list_banks(self):
        return [{"name": "Test Bank", "code": "058"}]

    # ``db=None`` keeps the same signature as the real and mock clients.
    def resolve_account(self, account_number, bank_code, db=None):
        return {"account_name": f"Holder {account_number[-4:]}"}

    def create_recipient(self, name, account_number, bank_code, db=None):
        return {"recipient_code": f"RCP_{account_number}"}

    def initiate_transfer(
        self, *, amount, recipient_code, reference, reason, db=None
    ):
        self.initiate_calls.append(reference)

        if self.network_error_once:
            self.network_error_once = False

            if self.lost_response:
                # Paystack got the request but we never saw the answer.
                self.transfers[reference] = {
                    "status": "pending", "transfer_code": "TRF_LOST"
                }

            raise PaystackAPIError("Could not connect to Paystack")

        if reference in self.transfers:
            raise PaystackAPIError(
                "Transfer with this reference already exists", 400
            )

        self.transfers[reference] = {
            "status": "pending",
            "transfer_code": f"TRF_{len(self.transfers) + 1}",
            "amount": amount
        }
        return {**self.transfers[reference], "reference": reference}

    def verify_transfer(self, reference, db=None):
        if reference not in self.transfers:
            raise PaystackAPIError("Transfer not found", 404)
        return {**self.transfers[reference], "reference": reference}


@pytest.fixture()
def db_engine():
    # Optional: run the whole suite against real PostgreSQL:
    #   TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/test pytest
    pg_url = os.environ.get("TEST_DATABASE_URL")

    if pg_url:
        engine = create_engine(pg_url)
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        yield engine
        Base.metadata.drop_all(engine)
        engine.dispose()
        return

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool
    )

    # Make SAVEPOINTs work on SQLite.
    @event.listens_for(engine, "connect")
    def _connect(dbapi_connection, _):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _begin(connection):
        connection.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def Session(db_engine, monkeypatch):
    factory = sessionmaker(
        bind=db_engine, autoflush=False, autocommit=False
    )

    # Background jobs open their own sessions: point them at the test DB.
    monkeypatch.setattr("app.services.jobs.SessionLocal", factory)
    return factory


@pytest.fixture()
def fake_paystack(monkeypatch):
    fake = FakePaystack()
    monkeypatch.setattr(paystack_sync, "get_paystack", lambda: fake)
    return fake


@pytest.fixture()
def client(Session, fake_paystack):
    reset_rate_limits()

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    fastapi_app.dependency_overrides[get_db] = override_get_db

    with TestClient(fastapi_app) as test_client:
        yield test_client

    fastapi_app.dependency_overrides.clear()


# ---------- helpers used by the tests ----------

class Account:
    def __init__(self, client, Session, email, token, user_id, account_number):
        self.client = client
        self.Session = Session
        self.email = email
        self.user_id = user_id
        self.account_number = account_number
        self.headers = {"Authorization": f"Bearer {token}"}

    def get(self, url, **kw):
        extra = kw.pop("headers", {})
        return self.client.get(url, headers={**self.headers, **extra}, **kw)

    def post(self, url, **kw):
        extra = kw.pop("headers", {})
        return self.client.post(url, headers={**self.headers, **extra}, **kw)

    def patch(self, url, **kw):
        extra = kw.pop("headers", {})
        return self.client.patch(url, headers={**self.headers, **extra}, **kw)

    def delete(self, url, **kw):
        extra = kw.pop("headers", {})
        return self.client.delete(url, headers={**self.headers, **extra}, **kw)

    def set_kyc(self, overall="verified", nin="verified", bvn="verified"):
        with self.Session() as db:
            record = db.query(KYC).filter(KYC.user_id == self.user_id).first()

            if record is None:
                record = KYC(user_id=self.user_id)
                db.add(record)

            record.overall_status = overall
            record.nin_status = nin
            record.bvn_status = bvn
            db.commit()


def make_account(client, Session, email="ada@example.com", number="9000000001"):
    response = client.post("/api/v1/auth/register", json={
        "first_name": "Ada", "last_name": "Obi", "email": email,
        "password": "Str0ngPassw0rd!"
    })
    assert response.status_code == 201, response.text
    user_id = response.json()["id"]

    login = client.post("/api/v1/auth/login", data={
        "username": email, "password": "Str0ngPassw0rd!"
    })
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]

    from uuid import UUID

    with Session() as db:
        db.add(VirtualAccount(
            user_id=UUID(user_id), provider="paystack",
            provider_customer_code=f"CUS_{number}",
            account_number=number, account_name="PaySplit - Ada",
            bank_name="Wema Bank", account_status="active",
            is_active=True, identification_status="verified"
        ))
        db.commit()

    return Account(client, Session, email, token, UUID(user_id), number)


def signed_post(client, payload):
    body = json.dumps(payload).encode()
    signature = hmac.new(
        os.environ["PAYSTACK_SECRET_KEY"].encode(), body, hashlib.sha512
    ).hexdigest()

    return client.post(
        "/api/v1/webhooks/paystack",
        content=body,
        headers={
            "x-paystack-signature": signature,
            "content-type": "application/json"
        }
    )


def pay_in(client, account, amount, reference="PAY_001"):
    return signed_post(client, {
        "event": "charge.success",
        "data": {
            "reference": reference, "amount": amount, "currency": "NGN",
            "status": "success", "channel": "dedicated_nuban",
            "customer": {"customer_code": f"CUS_{account.account_number}"},
            "authorization": {
                "receiver_bank_account_number": account.account_number
            }
        }
    })


def transfer_event(client, event, reference, code="TRF_1"):
    return signed_post(client, {
        "event": event,
        "data": {"reference": reference, "transfer_code": code}
    })

@pytest.fixture(autouse=True)
def _never_send_real_email(monkeypatch):
    """Tests must not depend on, or use, the keys in a local .env file."""
    from app.config import settings

    monkeypatch.setattr(settings, "resend_api_key", None)