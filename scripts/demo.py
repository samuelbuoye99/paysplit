"""End-to-end demo of the PaySplit API, in one command.

Runs the brief's exact scenario against a *running* API, printing what a
reviewer should see at each step. It uses the sandbox simulator, so it needs
no Paystack or KYC accounts and moves no money.

    make dev        # terminal 1: start the API (seeds the demo account)
    make demo       # terminal 2: this script

Point it elsewhere with DEMO_BASE_URL=https://your-api.onrender.com.

Every assertion is a money invariant from the brief: the 600,000 NGN salary
splits into 10% + 100k + 50k + 200k, the remainder is retained, the ledger
reconciles, a replayed pay-in changes nothing, a failed transfer refunds
exactly once, and a withdrawal pays back out to the user's bank.
"""
import os
import sys

import httpx

BASE = os.environ.get("DEMO_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
EMAIL = os.environ.get("DEMO_EMAIL", "demo@paysplit.example.com")
PASSWORD = os.environ.get("DEMO_PASSWORD", "Str0ngPassw0rd!")
NAIRA = 100

client = httpx.Client(base_url=BASE, timeout=60)
failures = []


def naira(kobo: int) -> str:
    return f"NGN {kobo / 100:,.2f}"


def step(number: str, title: str) -> None:
    print(f"\n\033[1m{number}. {title}\033[0m")


def check(label: str, actual, expected) -> None:
    ok = actual == expected
    mark = "\033[32mOK\033[0m" if ok else "\033[31mFAIL\033[0m"
    print(f"   [{mark}] {label}: {actual!r}" + ("" if ok else f" (expected {expected!r})"))

    if not ok:
        failures.append(label)


def main() -> int:
    print(f"PaySplit demo against {BASE}")

    step("0", "Health")
    health = client.get("/health")
    print("  ", health.status_code, health.json())

    if health.status_code != 200:
        print("\nIs the API running? `make dev` in another terminal.")
        return 1

    step("1", "Log in as the seeded demo user")
    login = client.post(
        "/api/v1/auth/login", data={"username": EMAIL, "password": PASSWORD}
    )

    if login.status_code != 200:
        print("  Could not log in:", login.status_code, login.text)
        print("  Run `make seed` first.")
        return 1

    token = login.json()["access_token"]
    auth = {"Authorization": f"Bearer {token}"}
    print("   logged in as", EMAIL)

    step("2", "Identity verification (KYC) and tier")
    kyc = client.get("/api/v1/kyc/me", headers=auth).json()
    print("   overall_status:", kyc["overall_status"])
    limits = client.get("/api/v1/wallet/balances", headers=auth).json()
    print("   kyc_tier:", limits["kyc_tier"],
          "| daily limit:", naira(limits["daily_transfer_limit"]))

    step("3", "Collection account (a virtual account that receives salary)")
    account = client.get("/api/v1/virtual-accounts/me", headers=auth).json()
    print("   ", account["bank_name"], account["account_number"])

    step("4", "Beneficiaries, savings goal and split rules")
    rules = client.get("/api/v1/split-rules", headers=auth).json()

    for rule in rules:
        kind = "fixed" if rule["allocation_type"] == "fixed" else "percentage"
        amount = (
            f"{rule['amount'] / 100:,.0f} NGN"
            if kind == "fixed"
            else f"{rule['amount'] / 100:.2f}%"
        )
        print(f"    #{rule['priority']} {rule['name']}: {amount}")

    if not rules:
        print("   No rules. Run `make seed`.")
        return 1

    step("5", "Preview the split (dry run: no money moves)")
    preview = client.post(
        "/api/v1/splits/preview", json={"amount": 600_000 * NAIRA},
        headers=auth
    ).json()
    print("   total:", naira(preview["total_amount"]),
          "| allocated:", naira(preview["allocated_amount"]),
          "| retained:", naira(preview["retained_amount"]))

    step("6", "A 600,000 NGN salary lands in the collection account")
    salary = 600_000 * NAIRA
    # Baselines so the demo can be run more than once on the same account:
    # every check below is about what *this* salary changed.
    baseline = client.get("/api/v1/wallet/balances", headers=auth).json()
    deposits_before = client.get(
        "/api/v1/transactions", params={"type": "salary_deposit"}, headers=auth
    ).json()["total"]
    transfers_before = client.get(
        "/api/v1/transactions", params={"type": "beneficiary_transfer"},
        headers=auth
    ).json()["total"]
    refunds_before = client.get(
        "/api/v1/transactions", params={"type": "refund"}, headers=auth
    ).json()["total"]
    pay_in = client.post("/api/v1/sandbox/pay-in", json={"amount": salary},
                         headers=auth)
    check("pay-in accepted", pay_in.status_code, 200)
    print("   processing_status:", pay_in.json().get("processing_status"))

    balances = client.get("/api/v1/wallet/balances", headers=auth).json()
    print("   collection :", naira(balances["collection_balance"]))
    print("   savings    :", naira(balances["savings_total"]))
    print("   available  :", naira(balances["available_balance"]))
    print("   reconciled :", balances["reconciled"])

    # Refunds from an earlier run may be waiting to be re-split, so compare
    # against the baseline rather than demanding an empty collection.
    check("collection drained by the split", balances["collection_balance"],
          baseline["collection_balance"])
    check("200,000 more saved", balances["savings_total"],
          baseline["savings_total"] + 200_000 * NAIRA)
    check("190,000 more kept (600 - 410)", balances["available_balance"],
          baseline["available_balance"] + 190_000 * NAIRA)
    check("ledger reconciles", balances["reconciled"], True)

    step("7", "The three bank transfers")
    txs = client.get("/api/v1/transactions",
                     params={"type": "beneficiary_transfer"}, headers=auth).json()
    updated = txs["items"][:3]                    # newest first
    check("three new transfers from this salary", txs["total"] - transfers_before, 3)
    check("no two transfers share a reference",
          len({item["reference"] for item in updated}), 3)
    txs = {"items": updated, "total": len(updated)}

    for item in txs["items"]:
        print(f"    {naira(item['amount']):>18}  {item['status']:<12} {item['reference']}")

    references = [item["reference"] for item in txs["items"]]

    step("8", "Paystack confirms one transfer; another fails and is refunded")
    before = client.get("/api/v1/wallet/balances", headers=auth).json()

    client.post("/api/v1/sandbox/transfers/outcome",
                json={"reference": references[0], "outcome": "success"},
                headers=auth)
    client.post("/api/v1/sandbox/transfers/outcome",
                json={"reference": references[1], "outcome": "failed"},
                headers=auth)

    after = client.get("/api/v1/wallet/balances", headers=auth).json()
    refund_line = client.get("/api/v1/transactions",
                             params={"type": "refund"}, headers=auth).json()
    refunds = refund_line["items"]                    # newest first
    check("the failed transfer was refunded",
          refund_line["total"] - refunds_before, 1)
    refunded = refunds[0]["amount"] if refunds else 0
    print("   refunded", naira(refunded), "back to the collection account")
    print("   collection before:", naira(before["collection_balance"]),
          "after:", naira(after["collection_balance"]))
    # Refunded money returns to COLLECTION so the next split can re-try it.
    check("refund credited exactly the failed amount",
          after["collection_balance"] - before["collection_balance"], refunded)
    check("still reconciled after the refund", after["reconciled"], True)

    step("9", "Replaying the same pay-in changes nothing")
    original = pay_in.json()["reference"]
    replay = client.post(
        "/api/v1/sandbox/pay-in",
        json={"amount": salary, "reference": original},
        headers=auth,
    )
    again = client.get("/api/v1/wallet/balances", headers=auth).json()
    print("   replay answered:", replay.status_code, replay.json().get("message"))
    check("replay is rejected as a duplicate", replay.status_code, 409)
    check("balances unchanged by the replay",
          again["available_balance"], after["available_balance"])
    deposits = client.get("/api/v1/transactions",
                          params={"type": "salary_deposit"},
                          headers=auth).json()
    check("the replay added no salary deposit",
          deposits["total"] - deposits_before, 1)

    step("10", "Receipt and statement")
    receipt = client.get(f"/api/v1/transactions/{txs['items'][0]['id']}/receipt",
                         headers=auth).json()
    print("   receipt", receipt["receipt_number"], "|",
          receipt["amount_formatted"], "| ledger lines:",
          len(receipt["ledger_entries"]))

    statement = client.get(
        "/api/v1/statements",
        params={"date_from": "2020-01-01", "date_to": "2030-12-31"},
        headers=auth,
    ).json()
    print("   opening:", naira(statement["opening_balance"]),
          "| in:", naira(statement["total_money_in"]),
          "| out:", naira(statement["total_money_out"]),
          "| closing:", naira(statement["closing_balance"]))
    check(
        "opening + in - out == closing",
        statement["opening_balance"] + statement["total_money_in"]
        - statement["total_money_out"],
        statement["closing_balance"],
    )

    step("11", "Withdraw part of the savings goal to the user's own bank")
    savings = client.get("/api/v1/savings", headers=auth).json()
    goal = savings[0]
    destination = client.get("/api/v1/beneficiaries", headers=auth).json()[0]

    withdrawal = client.post(
        "/api/v1/withdrawals",
        json={
            "amount": 50_000 * NAIRA,
            "destination_beneficiary_id": destination["id"],
            "savings_id": goal["id"],
        },
        headers=auth,
    )
    check("withdrawal accepted", withdrawal.status_code, 202)
    post_withdrawal = client.get("/api/v1/wallet/balances", headers=auth).json()
    print("   savings now:", naira(post_withdrawal["savings_total"]))
    check("savings reduced by the withdrawal",
          post_withdrawal["savings_total"], after["savings_total"] - 50_000 * NAIRA)
    check("still reconciled", post_withdrawal["reconciled"], True)

    step("12", "Notification feed")
    notes = client.get("/api/v1/notifications", headers=auth).json()
    for note in notes[:5]:
        print("   -", note["event_type"], "|", note["title"])

    print()
    if failures:
        print(f"\033[31m{len(failures)} check(s) failed:\033[0m")
        for item in failures:
            print("  -", item)
        return 1

    print("\033[32mAll checks passed. Every balance reconciled.\033[0m")
    return 0


if __name__ == "__main__":
    sys.exit(main())
