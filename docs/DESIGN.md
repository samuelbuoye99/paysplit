# Design notes

Short answers to the questions a reviewer is likely to ask, written down
because the code should not have to be read first.

## Layering

```
app/routes/        HTTP only: parse, authorise, call a service, shape a response
app/services/      the rules: split maths, ledger, payouts, KYC, limits, jobs
app/models/        SQLAlchemy tables; constraints live here too
app/migrations/    the schema, versioned
```

Business logic never lives in a route, and a service never raises an
`HTTPException`. That is why `split_math.compute_split` is a pure function
that can be tested 2,000 times in under a second.

## The split is a single database transaction

`run_split` does all of this in one transaction:

1. `SELECT ... FOR UPDATE` on the user row — concurrent runs queue behind it.
2. Look for an existing run for the same `cycle_key`; return it if present.
3. Read the collection balance **from the ledger**, not from a cached column.
4. Compute the plan with the pure function (funds available, savings caps,
   remaining daily limit).
5. Insert the `split_run`, one `transactions` row per allocation, and a
   balanced pair of `ledger_entries` for each — plus the retained remainder.

Either the whole split happens or none of it does. Transfers are *not* sent
inside that transaction: they are created `pending` and dispatched after the
commit, so a slow or failing provider can never roll back the split.

## Why the ledger, not balance columns

There is no `balance` column to drift. Every figure the API reports is a
`SUM` over append-only `ledger_entries`, with `balance = credits − debits`
per account code. A "balance" that disagrees with its history is therefore
impossible, and `GET /wallet/balances` can prove it: `reconciled` is true
only when debits equal credits *and* each savings goal's `current_amount`
matches its ledger. The demo asserts that after every money movement.

Savings goals keep a `current_amount` too, because the goal has a target and
a UI; it is checked against the ledger rather than trusted.

## Rounding

Percentages are basis points of the **total** being split and round **down**
(`(total * bps) // 10_000`). Integer division only: no float ever touches
money. Everything not allocated becomes the retained balance, so the
identity `allocated + retained == total` holds exactly, and a property test
checks it on 2,000 random rule sets.

Rounding down is the only safe direction: a user can never be credited one
kobo they did not earn.

## Idempotency, by layer

| Layer | Mechanism |
|---|---|
| Webhook delivery | `sha256(raw body)` in `webhook_events`, unique |
| The payment itself | deposit reference `dep-<provider ref>`, unique |
| A pay cycle | unique `(user_id, cycle_key)` on `split_runs` |
| A manual run | caller-supplied `Idempotency-Key`, which becomes the cycle key |
| A transfer | reference fixed at split time, reused on retry |
| A refund | reference `<transfer ref>-refund`, unique |

Each layer catches a different failure. A retried HTTP request is stopped by
the idempotency key; two cron workers are stopped by the unique constraint; a
retried transfer is stopped by Paystack's own duplicate-reference rule.

## Ambiguity is not failure

The dangerous case is "did the transfer go out?". On a timeout or a 5xx we
do not know, so we never mark it failed. The transfer stays `pending`, and
either the next dispatch or the reconcile job asks Paystack by reference.
Only a definite `failed`/`reversed` from the provider triggers the refund.

## Withdrawals

The ledger could only grow before: money entered as salary and left as
beneficiary transfers, but nothing returned a user's retained balance or
savings to them. `POST /withdrawals` debits `AVAILABLE` or `SAVINGS:<id>` and
credits `EXTERNAL`. It reuses the payout engine — same fixed reference, same
retry, same exactly-once refund — except the refund credits back to the
account the money came from, not to `COLLECTION`.

## KYC tiers

Tier is derived, never stored: any verified NIN/BVN is tier 1, all four
checks verified is tier 2. The daily limit is enforced at split time (the
plan skips a rule that would exceed it) and again at withdrawal time. Money
received while unverified is held in `COLLECTION` — not lost, and not
released until verification, when the next scheduled run or a manual run
splits it.

## Observability and operations

- Every sensitive action writes an `audit_logs` row with no PII in `details`.
- Notifications are written in the same transaction as the money movement,
  and emails are queued in a per-session outbox flushed **after** commit, so
  a rollback never sends a "you were paid" email.
- Jobs are callable from APScheduler (always-on host) and from
  `POST /internal/run-jobs` (a free host that sleeps). Running both is safe.

## What I would do next

- Move rate limiting to Redis and revoke refresh tokens on password change.
- Replace the in-process scheduler with a durable queue (Celery/Redis) if the
  volume justified it.
- Add a `GET /splits/{id}/export` PDF receipt, useful for real users.
