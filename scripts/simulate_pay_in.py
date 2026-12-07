"""Simulate a salary pay-in to a user's collection (virtual) account.

Paystack's sandbox cannot always push a real transfer into a dedicated
account, so this sends the SAME signed `charge.success` webhook Paystack
would send. It goes through the real endpoint and the real signature
check, so the whole pipeline (ledger, split, transfers) runs for real.

  python scripts/simulate_pay_in.py --account-number 1234567890 --amount 600000
  python scripts/simulate_pay_in.py --url https://your-api.onrender.com \
      --account-number 1234567890 --amount 600000
"""
import argparse
import hashlib
import hmac
import json
import os
import uuid

import httpx


def load_env_key() -> str:
    key = os.environ.get("PAYSTACK_SECRET_KEY")

    if key:
        return key

    try:
        with open(".env") as handle:
            for line in handle:
                if line.startswith("PAYSTACK_SECRET_KEY="):
                    return line.split("=", 1)[1].strip().strip('"')
    except FileNotFoundError:
        pass

    raise SystemExit("Set PAYSTACK_SECRET_KEY (env var or .env file)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--account-number", required=True,
                        help="The user's PaySplit virtual account number")
    parser.add_argument("--amount", type=float, required=True,
                        help="Amount in NAIRA, e.g. 600000")
    parser.add_argument("--reference", default=None,
                        help="Reuse a reference to test duplicate handling")
    args = parser.parse_args()

    reference = args.reference or f"SIM_{uuid.uuid4().hex[:12]}"
    payload = {
        "event": "charge.success",
        "data": {
            "reference": reference,
            "amount": round(args.amount * 100),          # kobo
            "currency": "NGN",
            "status": "success",
            "channel": "dedicated_nuban",
            "authorization": {
                "receiver_bank_account_number": args.account_number
            },
        },
    }

    body = json.dumps(payload).encode()
    signature = hmac.new(
        load_env_key().encode(), body, hashlib.sha512
    ).hexdigest()

    response = httpx.post(
        f"{args.url}/api/v1/webhooks/paystack",
        content=body,
        headers={
            "x-paystack-signature": signature,
            "content-type": "application/json",
        },
        timeout=60,
    )
    print(response.status_code, response.text)
    print("reference:", reference)


if __name__ == "__main__":
    main()
