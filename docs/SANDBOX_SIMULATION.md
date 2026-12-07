# Sandbox simulation (mock providers)

PaySplit has to be demonstrable **without** a Paystack dashboard, a KYC
vendor sign-up, or a naira of real money — and it has to be honest about
what is simulated versus what is real.

## The switch

Three independent settings, each `mock` by default:

| Setting | Controls | Real value |
|---|---|---|
| `PAYMENTS_PROVIDER` | transfers, recipients, bank list, account resolve | `paystack` |
| `DVA_PROVIDER` | the collection (dedicated virtual) account | `paystack` |
| `KYC_PROVIDER` | NIN, BVN, liveness, face match | `bytid` |

`GET /health` reports which are in use and sets `"simulated": true`, so a
reviewer can see at a glance whether a deployment is talking to real
sandboxes.

## What the simulator does *not* do

It does not stub the business logic. A simulated pay-in enters
`payment_events._handle_pay_in` — the exact function a signed Paystack
webhook calls — so the deposit, ledger postings, split engine, transfer
creation, notifications and reconciliation are all the production code. A
simulated transfer result enters `_handle_transfer_event`, so the status
change, the exactly-once refund and the user notification are the
production code. The only difference is the network hop.

That matters for the invariants the brief asks about: the simulator cannot
"pass" a test the real path would fail, because it *is* the real path.

## Simulated behaviours

**Pay-in.** `POST /api/v1/sandbox/pay-in {amount, reference?}` sends a
`charge.success` for your collection account. Reuse `reference` and you get
`409`: the second delivery moves no money, exactly like a replayed webhook.

**Payouts.** Every transfer answers `pending` first — the engine has to
handle the asynchronous case. `GET /api/v1/sandbox/payouts` lists what the
simulated bank was asked to pay. `POST /api/v1/sandbox/transfers/outcome`
resolves one as `success` or `failed`; `failed` posts one refund to the
source account.

**Duplicate protection.** The simulator keeps a unique record per transfer
reference and rejects a reused one with Paystack's duplicate-reference
error, so the retry path is exercised for real.

**KYC.** Any 11-digit NIN/BVN verifies and every field matches.
`00000000000` returns `not_found`, which is how the failure path (tier 0,
no payouts) is demonstrated. Liveness sessions always pass and are usable
for face match. `POST /api/v1/sandbox/kyc/verify-all` is a reviewer shortcut
to tier 2.

## Why it is safe

* Every `/api/v1/sandbox/*` route returns **404** unless the matching
  provider is `mock`. With real keys configured they do not exist.
* `ENVIRONMENT=production` requires a real `PAYSTACK_SECRET_KEY` at startup,
  so a live deployment cannot silently boot into simulation.
* The simulator writes payouts to `mock_payouts`, a table that means
  nothing to the ledger.

## Going fully real

Set `PAYSTACK_SECRET_KEY`, `BYTID_API_KEY`, and the three provider settings
to `paystack` / `paystack` / `bytid`. Then:

1. In the Paystack dashboard set the webhook URL to
   `https://<your-app>/api/v1/webhooks/paystack` and **turn off transfer
   OTP** (Settings → Preferences), otherwise transfers wait for an OTP.
2. KYC uses ByteID's NIN/BVN/liveness/face-match endpoints; the code and the
   state machine are unchanged.
3. Salary pay-ins then arrive as real `charge.success` webhooks; nothing
   else changes.
