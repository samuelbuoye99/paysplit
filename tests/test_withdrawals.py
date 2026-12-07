"""Withdrawals: money the user takes back out of PaySplit.

Covers the money invariants the brief cares about: balances reconcile after
the debit, a failed payout refunds exactly once to the right account, an
unverified user cannot withdraw, and the daily limit applies.
"""
from uuid import UUID

from sqlalchemy import select

from app.models.savings import Savings
from app.models.transaction import Transaction
from tests.conftest import make_account, pay_in, signed_post, transfer_event

NAIRA = 100


def _own_bank(acc):
    return acc.post(
        "/api/v1/beneficiaries",
        json={"account_number": "4444444444", "bank_code": "058"}
    ).json()


def test_withdraw_from_available_balance(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc()
    bank = _own_bank(acc)

    # A salary with no rules is all retained, so 50,000 sits in AVAILABLE.
    pay_in(client, acc, 50_000 * NAIRA)

    before = acc.get("/api/v1/wallet/balances").json()
    assert before["available_balance"] == 50_000 * NAIRA

    r = acc.post("/api/v1/withdrawals", json={
        "amount": 20_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
    })
    assert r.status_code == 202, r.text
    assert r.json()["transaction_type"] == "withdrawal"
    assert r.json()["status"] == "pending"

    after = acc.get("/api/v1/wallet/balances").json()
    assert after["available_balance"] == 30_000 * NAIRA
    assert after["reconciled"] is True

    # It was actually sent to the (fake) bank, exactly once.
    assert len(fake_paystack.initiate_calls) == 1

    transfer_event(client, "transfer.success", r.json()["reference"])
    txs = acc.get("/api/v1/transactions", params={"type": "withdrawal"}).json()
    assert txs["items"][0]["status"] == "successful"


def test_withdraw_from_savings_goal(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc()
    bank = _own_bank(acc)

    goal = acc.post("/api/v1/savings",
                    json={"name": "Rent", "target_amount": 100_000 * NAIRA}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Rent", "allocation_type": "fixed",
        "amount": 40_000 * NAIRA, "savings_id": goal["id"]})

    pay_in(client, acc, 40_000 * NAIRA)
    assert acc.get("/api/v1/wallet/balances").json()["savings_total"] == 40_000 * NAIRA

    r = acc.post("/api/v1/withdrawals", json={
        "amount": 15_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
        "savings_id": goal["id"],
    })
    assert r.status_code == 202, r.text

    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["savings_total"] == 25_000 * NAIRA
    assert bal["reconciled"] is True

    with Session() as db:
        saved = db.get(Savings, UUID(goal["id"]))
        assert saved.current_amount == 25_000 * NAIRA


def test_failed_withdrawal_refunds_to_the_savings_goal_once(
    client, Session, fake_paystack
):
    acc = make_account(client, Session)
    acc.set_kyc()
    bank = _own_bank(acc)

    goal = acc.post("/api/v1/savings",
                    json={"name": "Rent", "target_amount": 100_000 * NAIRA}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Rent", "allocation_type": "fixed",
        "amount": 30_000 * NAIRA, "savings_id": goal["id"]})
    pay_in(client, acc, 30_000 * NAIRA)

    r = acc.post("/api/v1/withdrawals", json={
        "amount": 10_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
        "savings_id": goal["id"],
    })
    reference = r.json()["reference"]

    transfer_event(client, "transfer.failed", reference)
    # Different body, same meaning: must not refund twice.
    signed_post(client, {"event": "transfer.failed", "id": 7,
                         "data": {"reference": reference}})

    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["savings_total"] == 30_000 * NAIRA        # restored, once
    assert bal["reconciled"] is True

    with Session() as db:
        refunds = db.scalars(select(Transaction).where(
            Transaction.transaction_type == "refund")).all()
    assert len(refunds) == 1


def test_unverified_user_cannot_withdraw(client, Session, fake_paystack):
    acc = make_account(client, Session)          # tier 0
    bank = _own_bank(acc)
    pay_in(client, acc, 10_000 * NAIRA)

    r = acc.post("/api/v1/withdrawals", json={
        "amount": 1_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
    })
    assert r.status_code == 422
    assert "verification" in r.json()["detail"].lower()


def test_cannot_withdraw_more_than_held(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc()
    bank = _own_bank(acc)
    pay_in(client, acc, 5_000 * NAIRA)

    r = acc.post("/api/v1/withdrawals", json={
        "amount": 9_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
    })
    assert r.status_code == 422
    assert "available" in r.json()["detail"].lower()


def test_withdrawal_respects_daily_limit(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc(overall="pending", nin="verified", bvn="pending")   # tier 1
    bank = _own_bank(acc)

    # Held money that never split (tier 1 cap is 100,000 NGN/day).
    pay_in(client, acc, 150_000 * NAIRA)
    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["kyc_tier"] == 1

    over = acc.post("/api/v1/withdrawals", json={
        "amount": 120_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
    })
    assert over.status_code == 422

    ok = acc.post("/api/v1/withdrawals", json={
        "amount": 90_000 * NAIRA,
        "destination_beneficiary_id": bank["id"],
    })
    assert ok.status_code == 202, ok.text


def test_cannot_withdraw_to_someone_elses_beneficiary(
    client, Session, fake_paystack
):
    alice = make_account(client, Session)
    alice.set_kyc()
    alice_bank = _own_bank(alice)

    bob = make_account(client, Session, email="bob@example.com",
                       number="9000000002")
    bob.set_kyc()
    pay_in(client, bob, 10_000 * NAIRA)

    r = bob.post("/api/v1/withdrawals", json={
        "amount": 1_000 * NAIRA,
        "destination_beneficiary_id": alice_bank["id"],
    })
    assert r.status_code == 422
