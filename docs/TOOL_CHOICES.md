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
