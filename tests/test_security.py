import hashlib
import hmac
import json

from tests.conftest import make_account, pay_in
from tests.test_engine import setup_scenario


def test_webhook_rejects_bad_signature(client):
    body = json.dumps({"event": "charge.success", "data": {}}).encode()
    r = client.post("/api/v1/webhooks/paystack", content=body,
                    headers={"x-paystack-signature": "0" * 128})
    assert r.status_code == 401


def test_users_cannot_touch_each_others_data(client, Session, fake_paystack):
    alice, ids = setup_scenario(client, Session, fake_paystack)
    pay_in(client, alice, 600_000 * 100)

    bob = make_account(client, Session, email="bob@example.com", number="9000000002")
    bob.set_kyc()

    rule_id = alice.get("/api/v1/split-rules").json()[0]["id"]
    tx_id = alice.get("/api/v1/transactions").json()["items"][0]["id"]

    for url in (
        f"/api/v1/beneficiaries/{ids['mother']}",
        f"/api/v1/savings/{ids['savings']}",
        f"/api/v1/split-rules/{rule_id}",
        f"/api/v1/transactions/{tx_id}",
        f"/api/v1/transactions/{tx_id}/receipt",
    ):
        assert bob.get(url).status_code == 404, url

    assert bob.delete(f"/api/v1/split-rules/{rule_id}").status_code == 404
    assert bob.patch(f"/api/v1/savings/{ids['savings']}",
                     json={"name": "hacked"}).status_code == 404

    # Bob cannot point his own rule at Alice's beneficiary.
    r = bob.post("/api/v1/split-rules", json={
        "name": "Steal", "allocation_type": "fixed", "amount": 100,
        "beneficiary_id": ids["mother"]})
    assert r.status_code == 404

    assert bob.get("/api/v1/transactions").json()["total"] == 0


def test_protected_endpoints_need_a_token(client):
    for url in ("/api/v1/wallet/balances", "/api/v1/transactions",
                "/api/v1/split-rules", "/api/v1/beneficiaries",
                "/api/v1/savings", "/api/v1/notifications"):
        assert client.get(url).status_code == 401, url


def test_percentage_rules_cannot_exceed_100(client, Session, fake_paystack):
    acc = make_account(client, Session)
    s = acc.post("/api/v1/savings", json={"name": "Aa", "target_amount": 10**9}).json()
    ok = acc.post("/api/v1/split-rules", json={
        "name": "Aa", "allocation_type": "percentage", "amount": 7000,
        "savings_id": s["id"]})
    assert ok.status_code == 201
    bad = acc.post("/api/v1/split-rules", json={
        "name": "Bb", "allocation_type": "percentage", "amount": 3001,
        "savings_id": s["id"]})
    assert bad.status_code == 422


def test_password_reset_is_single_use(client, Session, caplog, monkeypatch):
    import logging
    from app.config import settings
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "resend_api_key", None)
    caplog.set_level(logging.INFO)
    make_account(client, Session)

    # Unknown email gets the same answer (no account enumeration).
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@x.com"})
    known = client.post("/api/v1/auth/forgot-password", json={"email": "ada@example.com"})
    assert unknown.status_code == known.status_code == 202
    assert unknown.json() == known.json()

    token = None
    for record in caplog.records:
        if "reset-password?token=" in record.getMessage():
            token = record.getMessage().split("token=")[1].split()[0]
    assert token

    ok = client.post("/api/v1/auth/reset-password",
                     json={"token": token, "new_password": "NewPassw0rd!!"})
    assert ok.status_code == 200
    reuse = client.post("/api/v1/auth/reset-password",
                        json={"token": token, "new_password": "Another1Passw0rd"})
    assert reuse.status_code == 400

    login = client.post("/api/v1/auth/login",
                        data={"username": "ada@example.com", "password": "NewPassw0rd!!"})
    assert login.status_code == 200


def test_refresh_token_cannot_be_used_as_access_token(client, Session):
    make_account(client, Session)
    login = client.post("/api/v1/auth/login",
                        data={"username": "ada@example.com", "password": "Str0ngPassw0rd!"}).json()

    bad = client.get("/api/v1/auth/me",
                     headers={"Authorization": f"Bearer {login['refresh_token']}"})
    assert bad.status_code == 401

    fresh = client.post("/api/v1/auth/refresh", json={"refresh_token": login["refresh_token"]})
    assert fresh.status_code == 200
    me = client.get("/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {fresh.json()['access_token']}"})
    assert me.status_code == 200


def test_login_is_rate_limited(client, Session):
    make_account(client, Session)
    codes = [
        client.post("/api/v1/auth/login",
                    data={"username": "ada@example.com", "password": "wrong"}).status_code
        for _ in range(12)
    ]
    assert codes[0] == 401
    assert 429 in codes


def test_internal_jobs_endpoint_needs_key(client):
    assert client.post("/api/v1/internal/run-jobs").status_code == 401
