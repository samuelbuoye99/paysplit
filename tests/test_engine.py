from datetime import datetime, timezone

from sqlalchemy import func, select

from app.models.split_run import SplitRun
from app.models.transaction import Transaction
from app.services import jobs
from tests.conftest import make_account, pay_in, signed_post, transfer_event

NAIRA = 100  # kobo per naira


def setup_scenario(client, Session, fake):
    """The example from the brief: 600,000 income; 10% to a friend,
    100,000 to mother, 50,000 to brother, 200,000 saved."""
    acc = make_account(client, Session)
    acc.set_kyc()

    ids = {}
    for name, number in [("friend", "1111111111"), ("mother", "2222222222"),
                         ("brother", "3333333333")]:
        r = acc.post("/api/v1/beneficiaries",
                     json={"account_number": number, "bank_code": "058"})
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]

    r = acc.post("/api/v1/savings",
                 json={"name": "Rent", "target_amount": 1_000_000 * NAIRA})
    assert r.status_code == 201, r.text
    ids["savings"] = r.json()["id"]

    rules = [
        ("10% friend", "percentage", 1000, 1, "beneficiary_id", ids["friend"]),
        ("Mother", "fixed", 100_000 * NAIRA, 2, "beneficiary_id", ids["mother"]),
        ("Brother", "fixed", 50_000 * NAIRA, 3, "beneficiary_id", ids["brother"]),
        ("Save", "fixed", 200_000 * NAIRA, 4, "savings_id", ids["savings"]),
    ]
    for name, typ, amount, priority, key, target in rules:
        r = acc.post("/api/v1/split-rules", json={
            "name": name, "allocation_type": typ, "amount": amount,
            "priority": priority, key: target
        })
        assert r.status_code == 201, r.text

    return acc, ids


def test_full_flow_salary_arrives_and_splits(client, Session, fake_paystack):
    acc, ids = setup_scenario(client, Session, fake_paystack)

    response = pay_in(client, acc, 600_000 * NAIRA)
    assert response.status_code == 200
    assert response.json()["processing_status"] == "processed"

    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["collection_balance"] == 0
    assert bal["savings_total"] == 200_000 * NAIRA
    assert bal["available_balance"] == 190_000 * NAIRA   # 600 - 410
    assert bal["total_held"] == bal["savings_total"] + bal["available_balance"]
    assert bal["reconciled"] is True

    # Three transfers were sent to Paystack, once each, in the background.
    assert len(fake_paystack.initiate_calls) == 3
    assert len(set(fake_paystack.initiate_calls)) == 3

    txs = acc.get("/api/v1/transactions", params={"type": "beneficiary_transfer"}).json()
    assert txs["total"] == 3
    assert {t["status"] for t in txs["items"]} == {"processing"}

    # Paystack confirms each transfer.
    for tx in txs["items"]:
        transfer_event(client, "transfer.success", tx["reference"])

    txs = acc.get("/api/v1/transactions", params={"type": "beneficiary_transfer"}).json()
    assert {t["status"] for t in txs["items"]} == {"successful"}

    notes = acc.get("/api/v1/notifications").json()
    assert any(n["event_type"] == "split_completed" for n in notes)


def test_replayed_webhook_is_processed_once(client, Session, fake_paystack):
    acc, _ = setup_scenario(client, Session, fake_paystack)

    pay_in(client, acc, 600_000 * NAIRA)
    again = pay_in(client, acc, 600_000 * NAIRA)       # identical body
    assert "Duplicate" in again.json()["message"]

    # Same payment re-sent with different JSON (a new event hash).
    from tests.conftest import signed_post
    signed_post(client, {
        "event": "charge.success", "id": 99,
        "data": {
            "reference": "PAY_001", "amount": 600_000 * NAIRA, "currency": "NGN",
            "status": "success",
            "authorization": {"receiver_bank_account_number": acc.account_number},
            "customer": {"customer_code": "CUS_9000000001"}
        }
    })

    with Session() as db:
        deposits = db.scalar(select(func.count()).select_from(Transaction).where(
            Transaction.transaction_type == "salary_deposit"))
        runs = db.scalar(select(func.count()).select_from(SplitRun))

    assert deposits == 1
    assert runs == 1
    assert len(fake_paystack.initiate_calls) == 3


def test_unverified_user_cannot_disburse_until_verified(client, Session, fake_paystack):
    acc = make_account(client, Session)          # no KYC at all
    r = acc.post("/api/v1/savings", json={"name": "Rent", "target_amount": 10**9})
    acc.post("/api/v1/split-rules", json={
        "name": "Save", "allocation_type": "percentage", "amount": 5000,
        "savings_id": r.json()["id"]})

    pay_in(client, acc, 100_000 * NAIRA)

    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["collection_balance"] == 100_000 * NAIRA     # held, not split
    assert bal["kyc_tier"] == 0

    blocked = acc.post("/api/v1/splits/run", json={},
                       headers={"Idempotency-Key": "manual-key-0001"})
    assert blocked.status_code == 403

    acc.set_kyc()                                           # now verified
    ok = acc.post("/api/v1/splits/run", json={},
                  headers={"Idempotency-Key": "manual-key-0001"})
    assert ok.status_code == 200
    assert ok.json()["total_amount"] == 100_000 * NAIRA

    # Same key again: same run, nothing is split twice.
    again = acc.post("/api/v1/splits/run", json={},
                     headers={"Idempotency-Key": "manual-key-0001"})
    assert again.json()["id"] == ok.json()["id"]
    with Session() as db:
        assert db.scalar(select(func.count()).select_from(SplitRun)) == 1


def test_scheduler_never_double_runs_a_cycle(client, Session, fake_paystack):
    acc = make_account(client, Session)
    pay_in(client, acc, 50_000 * NAIRA)       # arrives unverified: stays in collection
    acc.set_kyc()

    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    first = jobs.run_scheduled_splits(now=now)
    second = jobs.run_scheduled_splits(now=now)

    assert first["processed"] == 1
    assert second["processed"] == 0           # nothing left, and cycle key exists

    with Session() as db:
        keys = db.scalars(select(SplitRun.cycle_key)).all()
    assert keys == ["cycle:2026-12"]

    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["collection_balance"] == 0
    assert bal["available_balance"] == 50_000 * NAIRA     # no rules: kept


def test_lost_response_does_not_pay_twice(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc()
    b = acc.post("/api/v1/beneficiaries",
                 json={"account_number": "1111111111", "bank_code": "058"}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Mum", "allocation_type": "fixed", "amount": 10_000 * NAIRA,
        "beneficiary_id": b["id"]})

    # Paystack receives the transfer but our connection drops.
    fake_paystack.network_error_once = True
    fake_paystack.lost_response = True
    pay_in(client, acc, 20_000 * NAIRA)

    # A later retry must find the original and not send a second payment.
    jobs.dispatch_transfers_job()
    jobs.reconcile_transfers_job()

    assert len(fake_paystack.transfers) == 1
    with Session() as db:
        tx = db.scalar(select(Transaction).where(
            Transaction.transaction_type == "beneficiary_transfer"))
        assert tx.status == "processing"
        assert tx.provider_reference == "TRF_LOST"


def test_request_that_never_arrived_is_retried_with_same_reference(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc()
    b = acc.post("/api/v1/beneficiaries",
                 json={"account_number": "1111111111", "bank_code": "058"}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Mum", "allocation_type": "fixed", "amount": 10_000 * NAIRA,
        "beneficiary_id": b["id"]})

    fake_paystack.network_error_once = True          # request never reached Paystack
    pay_in(client, acc, 20_000 * NAIRA)

    with Session() as db:
        tx = db.scalar(select(Transaction).where(
            Transaction.transaction_type == "beneficiary_transfer"))
        assert tx.status == "pending"                # not marked failed on a timeout
        reference = tx.reference

    jobs.dispatch_transfers_job()                    # the retry

    assert fake_paystack.initiate_calls == [reference, reference]
    assert len(fake_paystack.transfers) == 1


def test_failed_transfer_refunds_exactly_once(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc()
    b = acc.post("/api/v1/beneficiaries",
                 json={"account_number": "1111111111", "bank_code": "058"}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Mum", "allocation_type": "fixed", "amount": 10_000 * NAIRA,
        "beneficiary_id": b["id"]})
    pay_in(client, acc, 20_000 * NAIRA)

    with Session() as db:
        reference = db.scalar(select(Transaction.reference).where(
            Transaction.transaction_type == "beneficiary_transfer"))

    before = acc.get("/api/v1/wallet/balances").json()
    assert before["collection_balance"] == 0

    transfer_event(client, "transfer.failed", reference)
    # a different body, same meaning: must not refund twice
    signed_post(client, {"event": "transfer.failed", "id": 2,
                         "data": {"reference": reference}})

    after = acc.get("/api/v1/wallet/balances").json()
    assert after["collection_balance"] == 10_000 * NAIRA     # refunded once
    assert after["reconciled"] is True

    notes = acc.get("/api/v1/notifications").json()
    assert any(n["event_type"] == "transfer_failed" for n in notes)


def test_tier1_daily_limit_blocks_large_transfers(client, Session, fake_paystack):
    acc = make_account(client, Session)
    acc.set_kyc(overall="pending", nin="verified", bvn="pending")      # tier 1
    b = acc.post("/api/v1/beneficiaries",
                 json={"account_number": "1111111111", "bank_code": "058"}).json()
    acc.post("/api/v1/split-rules", json={
        "name": "Big", "allocation_type": "fixed", "amount": 500_000 * NAIRA,
        "beneficiary_id": b["id"]})

    pay_in(client, acc, 600_000 * NAIRA)

    assert fake_paystack.initiate_calls == []                # over the 100,000 cap
    bal = acc.get("/api/v1/wallet/balances").json()
    assert bal["available_balance"] == 600_000 * NAIRA
    assert bal["kyc_tier"] == 1


def test_preview_changes_nothing(client, Session, fake_paystack):
    acc, _ = setup_scenario(client, Session, fake_paystack)
    pay_in(client, acc, 600_000 * NAIRA)
    pay_in(client, acc, 100_000 * NAIRA, reference="PAY_002")

    before = acc.get("/api/v1/wallet/balances").json()
    r = acc.post("/api/v1/splits/preview", json={})
    assert r.status_code == 200
    assert acc.get("/api/v1/wallet/balances").json() == before


def test_statement_reconciles(client, Session, fake_paystack):
    acc, _ = setup_scenario(client, Session, fake_paystack)
    pay_in(client, acc, 600_000 * NAIRA)

    today = datetime.now(timezone.utc).date().isoformat()
    s = acc.get("/api/v1/statements", params={"date_from": today, "date_to": today}).json()

    assert s["opening_balance"] + s["total_money_in"] - s["total_money_out"] == s["closing_balance"]
    assert s["total_money_in"] == 600_000 * NAIRA
    # Paid out to beneficiaries: 60,000 + 100,000 + 50,000
    assert s["total_money_out"] == 210_000 * NAIRA

    bal = acc.get("/api/v1/wallet/balances").json()
    assert s["closing_balance"] == bal["total_held"]

    csv_response = acc.get("/api/v1/statements",
                           params={"date_from": today, "date_to": today, "format": "csv"})
    assert csv_response.headers["content-type"].startswith("text/csv")

    one = acc.get("/api/v1/transactions").json()["items"][0]
    receipt = acc.get(f"/api/v1/transactions/{one['id']}/receipt")
    assert receipt.status_code == 200
    assert receipt.json()["ledger_entries"]
