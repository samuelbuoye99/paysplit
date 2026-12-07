# Tool choices

| Need | Chosen | Why | Alternative considered |
|---|---|---|---|
| API framework | FastAPI | Typed request validation, automatic OpenAPI docs (a required deliverable), fast to build | Django REST: heavier; Go/Gin: fast but slower for me to deliver correctly |
| Database | PostgreSQL on Neon | Real transactions, row locks, unique and check constraints: the safety of the money flow is built on these | MongoDB: weaker transactional guarantees for a ledger |
| ORM / migrations | SQLAlchemy 2 + Alembic | Explicit control over transactions and locking; versioned schema | Raw SQL: more code, more mistakes |
| Validation | Pydantic | Rejects bad input at the edge; shared with FastAPI | Hand-written checks |
| Passwords | argon2 (pwdlib) | Current best practice, memory hard | bcrypt |
| Auth | JWT access plus refresh tokens | Stateless, simple for a mobile or web client | Server sessions (needs a session store) |
| Collection accounts and payouts | Paystack | Dedicated virtual accounts, Transfer API, signed webhooks, Nigerian banks | Flutterwave, Monnify |
| KYC | ByteID (NIN, BVN, liveness, face match) | Nigerian identity data with liveness and face match | Dojah |
| Scheduler | APScheduler plus a protected cron endpoint | Works in-process on an always-on host; the endpoint works on a sleeping free host | Celery plus Redis: more infrastructure than needed |
| Email | Resend | Simple API, free tier; logs instead of sending in development | Brevo, SendGrid |
| Hosting | Render (Docker) | Free tier, runs migrations on start | Koyeb, Fly.io |
| Tests | pytest with a fake Paystack | Offline and deterministic; also runs against real Postgres | Hitting the sandbox in tests (slow, flaky) |
| Money type | Integer kobo | No floating-point error | Decimal (fine, but integers are simpler to store and compare) |

## Notes on the simulator

The brief requires real provider sandboxes, and PaySplit is wired to them:
Paystack for collection accounts and transfers, ByteID for NIN/BVN and
liveness. Because a reviewer may not have either account, the same code also
ships with a **provider simulator** (`PAYMENTS_PROVIDER=mock` etc.) that
swaps only the network hop. This is a deliberate trade-off: a reviewer can
prove every money invariant in five minutes, and flipping three environment
variables makes the integration real with no code change.

| Need | Chosen | Why | Alternative considered |
|---|---|---|---|
| Collection account + payouts (sandbox) | Paystack | Dedicated virtual accounts, Transfer API, signed webhooks, Nigerian banks | Flutterwave, Monnify |
| KYC (sandbox) | ByteID (NIN, BVN, liveness, face match) | Nigerian identity data with liveness and face match | Dojah |
| Email | Resend | Simple API, free tier; logs instead of sending in development | Brevo, SendGrid |
| Scheduler | APScheduler plus a protected cron endpoint | Works in-process on an always-on host; the endpoint works on a sleeping free host | Celery plus Redis: more infrastructure than needed |
| Hosting | Render (Docker) | Free tier, runs migrations on start | Koyeb, Fly.io |
| Tests | pytest with a fake Paystack, plus a real-Postgres job in CI | Offline and deterministic; the same suite also runs on PostgreSQL | Hitting the sandbox in tests (slow, flaky) |
| Money type | Integer kobo in `BIGINT` | No floating-point error; 64-bit removes the old ~21M NGN ceiling | Decimal (fine, but integers are simpler to store and compare) |
| Local database | SQLite for a one-command run, PostgreSQL everywhere else | `make dev` needs no server; production semantics are Postgres, and CI runs the suite on Postgres | Requiring Docker for the first run |
