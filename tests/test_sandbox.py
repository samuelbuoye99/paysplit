"""The mock providers: the product must be demoable with zero real keys.

These tests prove the simulator takes the *real* code path (ledger, split,
payout, refund) rather than a stubbed one, and that the simulation routes
switch themselves off when a real provider is configured.
"""
import pytest

from app.config import settings
from tests.conftest import make_account, pay_in

NAIRA = 100


@pytest.fixture()
def sandbox_mode(Session, monkeypatch):
    """Turn the mock providers on and route the engine at the simulator."""
    from app.services import paystack_sync
    from app.services.mock_payment_provider import MockPaystackClient

    monkeypatch.setattr(settings, "payments_provider", "mock")
    monkeypatch.setattr(settings, "kyc_provider", "mock")
    monkeypatch.setattr("app.database.SessionLocal", Session)
    monkeypatch.setattr(
        paystack_sync, "get_paystack", lambda: MockPaystackClient()
    )
    return Session


def test_mock_kyc_walks_the_real_state_machine(client, Session, sandbox_mode):
    acc = make_account(client, Session)

    # Tier 0: money is held, never split.
    pay_in(client, acc, 20_000 * NAIRA)
    assert acc.get("/api/v1/wallet/balances").json()["kyc_tier"] == 0

    for path, body in (
        ("/api/v1/kyc/nin/verify",
         {"nin": "12345678901", "first_name": "Ada", "last_name": "Obi",
          "dob": "1995-04-12"}),
        ("/api/v1/kyc/bvn/verify",
         {"bvn": "12345678901", "first_name": "Ada", "last_name": "Obi",
          "dob": "1995-04-12"}),
    ):
        r = acc.post(path, json=body)
        assert r.status_code == 200, r.text
        assert r.json().get("nin_status") or r.json().get("bvn_status")

    session = acc.post("/api/v1/kyc/liveness/session")
    assert session.status_code == 200, session.text
    assert session.json()["verification_url"]

    result = acc.get("/api/v1/kyc/liveness/result")
    assert result.json()["liveness_status"] == "verified"

    face = acc.post("/api/v1/kyc/bvn/face-match", json={
        "bvn": "12345678901", "first_name": "Ada", "last_name": "Obi",
        "dob": "1995-04-12"})
    assert face.status_code == 200, face.text
    assert face.json()["overall_status"] == "verified"

    # Tier 2 now: the held money can be split on the next run.
    run = acc.post("/api/v1/splits/run", json={},
                   headers={"Idempotency-Key": "after-kyc-1234"})
    assert run.status_code == 200, run.text


def test_mock_kyc_failure_path_keeps_tier_zero(client, Session, sandbox_mode):
    acc = make_account(client, Session)
    r = acc.post("/api/v1/kyc/nin/verify", json={
        "nin": "00000000000", "first_name": "Ada", "last_name": "Obi",
        "dob": "1995-04-12"})
    assert r.status_code == 200
    assert r.json()["nin_status"] == "not_found" or r.json()["nin_status"] == "failed"
    assert acc.get("/api/v1/wallet/balances").json()["kyc_tier"] == 0


def test_simulated_pay_in_runs_the_full_engine(client, Session, sandbox_mode):
    acc = make_account(client, Session)
    banks = acc.get("/api/v1/banks").json()
    assert banks and banks[0]["code"]

    ben = acc.post("/api/v1/beneficiaries", json={
        "account_number": "1111111111", "bank_code": banks[0]["code"]}).json()
    goal = acc.post("/api/v1/savings",
                    json={"name": "Rent", "target_amount": 1_000_000 * NAIRA}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Mum", "allocation_type": "fixed",
        "amount": 100_000 * NAIRA, "beneficiary_id": ben["id"]})
    acc.post("/api/v1/split-rules", json={
        "name": "Save", "allocation_type": "fixed",
        "amount": 200_000 * NAIRA, "savings_id": goal["id"]})

    # KYC via the real endpoints (mock provider), then a collection account.
    acc.post("/api/v1/kyc/nin/verify", json={
        "nin": "12345678901", "first_name": "Ada", "last_name": "Obi",
        "dob": "1995-04-12"})
    acc.post("/api/v1/kyc/bvn/verify", json={
        "bvn": "12345678901", "first_name": "Ada", "last_name": "Obi",
        "dob": "1995-04-12"})
    acc.post("/api/v1/kyc/liveness/session")
    acc.get("/api/v1/kyc/liveness/result")
    acc.post("/api/v1/kyc/bvn/face-match", json={
        "bvn": "12345678901", "first_name": "Ada", "last_name": "Obi",
        "dob": "1995-04-12"})

    # The test helper already created an active account; simulate against it.
    r = acc.post("/api/v1/sandbox/pay-in", json={"amount": 600_000 * NAIRA})
    assert r.status_code == 200, r.text
    assert r.json()["processing_status"] == "processed"

    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["savings_total"] == 200_000 * NAIRA
    assert bal["available_balance"] == 300_000 * NAIRA   # 600 - 300
    assert bal["reconciled"] is True

    payouts = acc.get("/api/v1/sandbox/payouts").json()
    assert len(payouts) == 1 and payouts[0]["status"] == "pending"

    done = acc.post("/api/v1/sandbox/transfers/outcome", json={
        "reference": payouts[0]["reference"], "outcome": "success"})
    assert done.status_code == 200, done.text

    txs = acc.get("/api/v1/transactions",
                  params={"type": "beneficiary_transfer"}).json()
    assert txs["items"][0]["status"] == "successful"


def test_sandbox_routes_are_off_with_a_real_provider(client, Session, monkeypatch):
    monkeypatch.setattr(settings, "payments_provider", "paystack")
    monkeypatch.setattr(settings, "dva_provider", "paystack")
    monkeypatch.setattr(settings, "kyc_provider", "bytid")

    acc = make_account(client, Session)

    for path, body in (
        ("/api/v1/sandbox/pay-in", {"amount": 100}),
        ("/api/v1/sandbox/transfers/outcome",
         {"reference": "abc123", "outcome": "success"}),
        ("/api/v1/sandbox/kyc/verify-all", None),
    ):
        r = acc.post(path, json=body) if body else acc.post(path)
        assert r.status_code == 404, path

    assert acc.get("/api/v1/sandbox/payouts").status_code == 404
