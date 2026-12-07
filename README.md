# PaySplit API

Backend for automatic salary splitting. A user's salary lands in a personal
collection (virtual) account; PaySplit splits it by the user's rules into
bank transfers to beneficiaries and internal savings goals, and keeps
what is left.

**Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (Neon),
Paystack (virtual accounts and transfers), ByteID (KYC), Resend (email),
APScheduler. Tool choices and reasons: [docs/TOOL_CHOICES.md](docs/TOOL_CHOICES.md).

> All money is an **integer in kobo** (100 kobo = 1 NGN). Percentages are
> **basis points** (1000 = 10%). Floats are never used for money.

## Run locally

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in the keys
alembic upgrade head
uvicorn app.main:app --reload   # docs at http://127.0.0.1:8000/docs
```

Tests (offline, Paystack is faked): `pytest`.
Against real Postgres: `TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/test pytest`.

## How the money moves

```
Salary --> Paystack virtual account --(charge.success webhook)--> COLLECTION
COLLECTION --split rules--> beneficiary transfers (Paystack) | savings goals | AVAILABLE (kept)
```

1. **Pay-in.** A signed `charge.success` webhook is verified (HMAC-SHA512),
   deduplicated, matched to the user's virtual account, recorded as a
   `salary_deposit`, and credited to `COLLECTION` in the ledger.
2. **Split.** `run_split` locks the user, loads active rules, and computes
   the allocation with a pure function (`app/services/split_math.py`).
   It writes a `split_run`, one transaction per allocation and balanced
   ledger entries, all in one database transaction.
3. **Payout.** After the commit, each pending beneficiary transfer is sent
   to Paystack. Results arrive by `transfer.*` webhooks (and a reconcile
   job asks Paystack about any that are stuck).
4. **Failure.** A failed or reversed transfer posts a compensating `refund`
   entry (once) and notifies the user.

### Split rules (decisions)

- Rules run by `priority` (1 first), then creation order.
- `fixed` = kobo. `percentage` = basis points of the **total** being split,
  rounded **down**.
- A rule is paid in full or skipped (never half-paid), except a savings goal
  that is nearly full, which only receives what it can still hold.
- A rule is skipped when funds are insufficient or the daily transfer limit
  would be exceeded. The reasons are saved on the split run and sent to the user.
- Anything not allocated (rounding, skipped rules, rules under 100%) is
  **retained** in the user's `AVAILABLE` balance, so
  `allocated + retained == total` always. A test checks this on 2,000 random cases.
- Active percentage rules cannot add up to more than 100%.

### Ledger

Double-entry and append-only. Accounts per user: `EXTERNAL`, `COLLECTION`,
`AVAILABLE`, `SAVINGS:<id>`. Every transaction posts equal debit and credit
amounts, so debits always equal credits. `GET /wallet/balances` reports
`reconciled: true` only when that holds and each savings goal matches its ledger.

### Never paying twice

| Risk | Protection |
|---|---|
| Webhook replayed | `webhook_events` unique hash; deposits also unique by reference |
| Same pay cycle run twice (deposit, cron, two workers) | unique `(user_id, cycle_key)` on `split_runs` plus a row lock on the user |
| Manual split double-click | required `Idempotency-Key` header becomes the cycle key |
| Transfer retried after a timeout | the transfer `reference` is fixed when the split runs and reused on every retry; Paystack rejects duplicate references; we verify by reference before deciding |
| Timeout marked as failure | timeouts and 5xx never mark a transfer failed: it stays `pending` and is retried |
| Failed transfer refunded twice | refund reference is `<reference>-refund` (unique) |

### KYC tiers and limits

- **Tier 0** nothing verified: money is received and held, **no splitting or payouts**.
- **Tier 1** NIN or BVN verified: payouts capped (default 100,000 NGN/day).
- **Tier 2** NIN, BVN, liveness and face match verified: default 5,000,000 NGN/day.

Limits are env settings and enforced in one place (`limits_service.py`). Savings
moves are internal and not limited. A user who verifies later has held funds
split by the next scheduled run or by `POST /splits/run`.

## Security

- Passwords hashed with argon2. Short-lived access token plus refresh token
  (typed, so a refresh token cannot be used as an access token).
- Password reset: single-use token, 30 minute expiry, only its hash is stored,
  and the endpoint answers the same whether or not the email exists.
- Every resource query is scoped to the logged-in user. Other users' IDs return 404.
- Webhook signature checked on the raw body with a constant-time compare.
- Rate limits on login, register and password reset (in-memory: single instance).
- Audit log of sensitive actions. It never stores passwords, tokens, BVN or NIN.
- Secrets only from environment variables (`.env` is git-ignored).

## Endpoints

Full interactive docs at `/docs`, spec at [docs/openapi.json](docs/openapi.json),
Postman collection at [docs/PaySplit.postman_collection.json](docs/PaySplit.postman_collection.json).

- **Auth:** register, login, refresh, forgot/reset password, me
- **KYC / collection account:** NIN, BVN, liveness, face match, virtual account
- **Beneficiaries:** list banks, create (account name resolved by the bank), list, get, deactivate, delete
- **Savings goals:** create, list, get, update, delete (only when empty)
- **Split rules:** create, list, get, update, delete
- **Splits:** preview (dry run), run (manual, idempotent), history, detail
- **Money views:** balances, transactions (filter and paginate), receipt, statement (JSON or CSV)
- **Notifications:** list, mark read
- **Webhooks:** `POST /api/v1/webhooks/paystack`
- **Ops:** `POST /api/v1/internal/run-jobs` (header `X-Internal-Key`)

## Deploy (Render free tier)

1. Push to GitHub, then create a Render **Blueprint** from `render.yaml`
   (or a Docker web service). Migrations run on start.
2. Set `DATABASE_URL` (Neon), `PAYSTACK_SECRET_KEY`, `BYTID_API_KEY`,
   `RESEND_API_KEY`, `APP_BASE_URL`.
3. In the Paystack dashboard set the webhook URL to
   `https://<your-app>/api/v1/webhooks/paystack` and **turn off transfer OTP**
   (Settings, Preferences), otherwise transfers wait for an OTP.
4. Free instances sleep. Create a free cron job (cron-job.org or a GitHub
   Action) that calls `POST /api/v1/internal/run-jobs` with `X-Internal-Key`
   every 5 to 15 minutes. It runs the pay-cycle sweep, sends pending transfers
   and reconciles stuck ones. On a host that stays awake set `ENABLE_SCHEDULER=true`.

## Demo script (about 4 minutes)

1. Register and log in. Show `/docs`.
2. Complete KYC. Show `GET /kyc/me` and the verification email or notification.
3. Create the virtual account and note the account number.
4. Add three beneficiaries, a savings goal and four rules
   (10% to a friend, 100,000 to mum, 50,000 to a brother, 200,000 saved).
5. `POST /splits/preview` to show the plan.
6. Simulate a 600,000 NGN salary:
   `python scripts/simulate_pay_in.py --url <api> --account-number <number> --amount 600000`
7. Show balances (190,000 kept, 200,000 saved, `reconciled: true`), the three
   transfers, a receipt and the statement.
8. Replay the same webhook (`--reference` flag) and show nothing changes.
9. Show a failed transfer being refunded, and an unverified user being blocked.

## Known limits and trade-offs

- Amounts are stored as 32-bit integers (max about 21 million NGN per transaction).
- The rate limiter is per process. Use Redis for several instances.
- Access tokens cannot be revoked before they expire (30 minutes).
- Sandbox behaviour (virtual account creation, account resolve and
  transfers in test mode) depends on your Paystack account; see the Postman collection.
