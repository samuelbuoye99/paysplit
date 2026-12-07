# PaySplit API

Backend for automatic salary splitting. A user's salary lands in a personal
collection (virtual) account; PaySplit splits it by the user's rules into
bank transfers to beneficiaries and internal savings goals, and keeps what
is left. Money can be withdrawn back out to the user's own bank account.

**Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (Neon),
Paystack (collection accounts and transfers), ByteID (KYC), Resend (email),
APScheduler. Tools and reasons: [docs/TOOL_CHOICES.md](docs/TOOL_CHOICES.md).

> All money is an **integer in kobo** (100 kobo = 1 NGN). Percentages are
> **basis points** (1000 = 10%). Floats are never used for money.

## Run it in one command

No third-party accounts, no keys, no Docker needed:

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
make dev          # .env + schema + demo data + API on :8000
```

Then, in a second terminal:

```bash
make demo         # runs the whole scenario and checks every balance
```

* Interactive API docs: <http://127.0.0.1:8000/docs>
* Demo account: `demo@paysplit.example.com` / `Str0ngPassw0rd!`
* OpenAPI spec: [docs/openapi.json](docs/openapi.json)
* Postman collection: [docs/PaySplit.postman_collection.json](docs/PaySplit.postman_collection.json)

`make dev` uses **provider simulators** (see below) so the entire product —
KYC, pay-in, split, payouts, refunds, withdrawals — is exercised end to end
with no sign-ups. Every simulated request takes the same code path as the
real webhook or provider call; only the network hop is synthetic. Details
and the safety rails: [docs/SANDBOX_SIMULATION.md](docs/SANDBOX_SIMULATION.md).

### Other ways to run it

```bash
make test                     # 35 tests, offline
make serve                    # just the API, against the existing database
docker compose up --build     # Postgres + API, same mock providers
```

Against real PostgreSQL:

```bash
export DATABASE_URL=postgresql://user:pass@host/db
python scripts/dev_setup.py   # alembic upgrade head
pytest                        # TEST_DATABASE_URL=... to run the suite on PG
```

## How the money moves

```
Salary → collection (virtual) account ──charge.success webhook──▶ COLLECTION
COLLECTION ──split rules──▶ beneficiary transfers | savings goals | AVAILABLE
AVAILABLE / SAVINGS ──withdrawal──▶ the user's own bank account
```

1. **Pay-in.** A signed `charge.success` webhook is verified (HMAC-SHA512),
   deduplicated, matched to the user's collection account, recorded as a
   `salary_deposit`, and credited to `COLLECTION` in the ledger.
2. **Split.** `run_split` locks the user, loads active rules, and computes
   the allocation with a pure function (`app/services/split_math.py`). It
   writes a `split_run`, one transaction per allocation, and balanced ledger
   entries — all in one database transaction.
3. **Payout.** After the commit, each pending transfer is sent to Paystack.
   Results arrive by `transfer.*` webhooks, and a reconcile job asks Paystack
   about anything stuck in `processing`.
4. **Failure.** A failed or reversed transfer posts a compensating `refund`
   entry (**once**) back to the account the money came from, and notifies
   the user.
5. **Withdrawal.** The user can move `AVAILABLE` or a savings goal back to
   their own bank account. Same reference discipline, same exactly-once
   refund, same daily limit.

### Split rules (decisions)

- Rules run by `priority` (1 first), then creation order.
- `fixed` = kobo. `percentage` = basis points of the **total** being split,
  rounded **down**.
- A rule is paid in full or skipped (never half-paid), except a savings goal
  that is nearly full, which only receives what it can still hold.
- A rule is skipped when funds are insufficient or the daily transfer limit
  would be exceeded. The reasons are saved on the split run and sent to the
  user.
- Anything not allocated (rounding, skipped rules, rules under 100%) is
  **retained** in `AVAILABLE`, so `allocated + retained == total` always.
  A test checks this on 2,000 random cases.
- Active percentage rules cannot add up to more than 100%.

### Ledger

Double-entry and append-only. Accounts per user: `EXTERNAL`, `COLLECTION`,
`AVAILABLE`, `SAVINGS:<id>`. Every transaction posts equal debit and credit
amounts, so debits always equal credits. `GET /wallet/balances` reports
`reconciled: true` only when that holds and each savings goal matches its
ledger — the demo script asserts this after every step.

### Never paying twice

| Risk | Protection |
|---|---|
| Webhook replayed | `webhook_events` unique hash; deposits also unique by reference |
| Same pay cycle run twice (deposit, cron, two workers) | unique `(user_id, cycle_key)` on `split_runs` plus a row lock on the user |
| Manual split double-click | required `Idempotency-Key` header becomes the cycle key |
| Transfer retried after a timeout | the transfer `reference` is fixed when the split runs and reused on every retry; Paystack rejects duplicate references; we verify by reference before deciding |
| Timeout marked as failure | timeouts and 5xx never mark a transfer failed: it stays `pending` and is retried |
| Failed transfer refunded twice | refund reference is `<reference>-refund` (unique) |
| Withdrawal paid twice | same fixed-reference rule as transfers, same refund path |

### KYC tiers and limits

- **Tier 0** nothing verified: money is received and held, **no splitting or payouts**.
- **Tier 1** NIN or BVN verified: payouts capped (default 100,000 NGN/day).
- **Tier 2** NIN, BVN, liveness and face match verified: default 5,000,000 NGN/day.

Limits are env settings, enforced in one place (`limits_service.py`), and
count beneficiary transfers *and* withdrawals. Savings moves are internal
and not limited. A user who verifies later has held funds split by the next
scheduled run or by `POST /splits/run`.

## Security

- Passwords hashed with argon2. Short-lived access token plus refresh token
  (typed, so a refresh token cannot be used as an access token).
- Password reset: single-use token, 30 minute expiry, only its hash stored,
  and the endpoint answers the same whether or not the email exists.
- Every resource query is scoped to the logged-in user. Other users' IDs
  return 404.
- Webhook signature checked on the raw body with a constant-time compare.
- Rate limits on login, register and password reset (in-memory: single
  instance).
- Audit log of sensitive actions; it never stores passwords, tokens, BVN or
  NIN.
- Secrets only from environment variables (`.env` is git-ignored). Provider
  keys are required at startup only when the real provider is selected, so a
  live deployment cannot silently run in simulation.
- Startup config is validated: production requires `JWT_SECRET_KEY` and
  `PAYSTACK_SECRET_KEY`.

## Endpoints

Full interactive docs at `/docs`. 51 operations across 42 paths.

- **Auth:** register, login, refresh, forgot/reset password, me
- **KYC / collection account:** NIN, BVN, liveness, face match, virtual account
- **Beneficiaries:** list banks, create (account name resolved by the bank), list, get, deactivate, delete
- **Savings goals:** create, list, get, update, delete (only when empty)
- **Split rules:** create, list, get, update, delete
- **Splits:** preview (dry run), run (manual, idempotent), history, detail
- **Withdrawals:** pay available balance or a savings goal to your bank
- **Money views:** balances, transactions (filter and paginate), receipt, statement (JSON or CSV)
- **Notifications:** list, mark read
- **Webhooks:** `POST /api/v1/webhooks/paystack`
- **Sandbox:** simulated pay-in, payout outcomes, KYC (mock providers only)
- **Ops:** `POST /api/v1/internal/run-jobs` (header `X-Internal-Key`)

## Deploy (Render free tier)

1. Push to GitHub, then create a Render **Blueprint** from `render.yaml`
   (or a Docker web service).
2. Set `DATABASE_URL` (Neon), and either leave the providers `mock` to show
   the product, or set `PAYSTACK_SECRET_KEY`, `BYTID_API_KEY`,
   `PAYMENTS_PROVIDER=paystack`, `DVA_PROVIDER=paystack`, `KYC_PROVIDER=bytid`
   plus `RESEND_API_KEY` and `APP_BASE_URL` for the real sandboxes.
3. Real Paystack: in the dashboard set the webhook URL to
   `https://<your-app>/api/v1/webhooks/paystack` and **turn off transfer OTP**
   (Settings → Preferences), otherwise transfers wait for an OTP.
4. Free instances sleep. Create a free cron job (cron-job.org or a GitHub
   Action) that calls `POST /api/v1/internal/run-jobs` with `X-Internal-Key`
   every 5 to 15 minutes. It runs the pay-cycle sweep, sends pending transfers
   and reconciles stuck ones. On a host that stays awake set
   `ENABLE_SCHEDULER=true`.

## Demo script (about 4 minutes)

```bash
make dev     # terminal 1
make demo    # terminal 2
```

`scripts/demo.py` walks the brief's example and asserts each step:

1. Log in; show KYC status and the daily limit for the user's tier (`/health`
   shows whether providers are simulated).
2. Show the collection account number.
3. Show the rules: 10% to a friend, 100,000 to mum, 50,000 to brother,
   200,000 saved.
4. `POST /splits/preview` for a 600,000 salary — nothing moves.
5. Pay in 600,000: the split runs, three transfers are queued, 190,000 is
   kept, 200,000 is saved, `reconciled: true`.
6. Confirm one transfer, fail another: exactly one refund appears and the
   balance still reconciles.
7. Replay the same pay-in: `409`, no extra deposit, no change.
8. Receipt and statement (`opening + in − out == closing`).
9. Withdraw 50,000 from the savings goal to the user's bank: savings drop,
   ledger still reconciles.
10. Show the notification feed.

Against a deployment: `DEMO_BASE_URL=https://your-api.onrender.com make demo`.

## Known limits and trade-offs

- The rate limiter is per process. Use Redis for several instances.
- Access tokens cannot be revoked before they expire (30 minutes).
- The scheduler is in-process (APScheduler); on a sleeping free host use the
  cron endpoint. Both are safe to run together: the cycle key prevents
  double runs.
- Withdrawals debit immediately and refund on failure, so a slow provider
  shows money as "in transit" on the statement until it resolves.
- Emails are logged, not sent, when `RESEND_API_KEY` is empty.
