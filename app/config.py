"""Application settings, read from environment variables (or ``.env``).

Two ways to run PaySplit:

* **Sandbox simulator** (default when nothing is configured): all three
  providers are ``mock`` and the app boots with no third-party account. The
  whole product, from KYC to payouts, can be exercised end to end.
* **Real sandboxes**: set ``PAYSTACK_SECRET_KEY``, ``BYTID_API_KEY`` and the
  matching ``*_PROVIDER=paystack`` / ``kyc_provider=bytid``. Provider keys
  are then required and the app refuses to start without them, so a
  misconfigured live deployment fails loudly instead of silently simulating.
"""
import secrets

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    database_url: SecretStr

    jwt_secret_key: SecretStr | None = None
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # Provider keys are only required when the real provider is selected.
    bytid_api_key: SecretStr | None = None
    paystack_secret_key: SecretStr | None = None

    # Providers. "mock" is a documented sandbox simulator: it lets the API be
    # demonstrated end to end with no paid/provider keys. Never use it with
    # real money (see docs/SANDBOX_SIMULATION.md).
    dva_provider: str = "mock"            # paystack | mock
    payments_provider: str = "mock"       # paystack | mock
    kyc_provider: str = "mock"            # bytid | mock

    # App behaviour
    environment: str = "development"
    app_base_url: str = "http://localhost:3000"

    # Email (Resend). If no key is set, emails are logged instead of sent.
    resend_api_key: SecretStr | None = None
    mail_from: str = "PaySplit <onboarding@resend.dev>"

    # Scheduler / cron
    enable_scheduler: bool = False
    internal_job_key: SecretStr | None = None

    # Tiered disbursement limits per day, in kobo
    tier1_daily_limit: int = 10_000_000       # 100,000 NGN
    tier2_daily_limit: int = 500_000_000      # 5,000,000 NGN

    @property
    def using_mocks(self) -> bool:
        return "mock" in {
            self.dva_provider.lower(),
            self.payments_provider.lower(),
            self.kyc_provider.lower(),
        }

    @property
    def webhook_secret(self) -> str:
        """Secret used to verify Paystack webhook signatures.

        Paystack signs with the secret key, so there is only one value; the
        property documents that and keeps the fallback in one place.
        """
        return (
            self.paystack_secret_key.get_secret_value()
            if self.paystack_secret_key is not None
            else "sandbox-webhook-secret"
        )

    @model_validator(mode="before")
    @classmethod
    def _blank_means_missing(cls, values):
        """Treat ``KEY=`` in a .env file as unset, not as an empty secret."""
        if isinstance(values, dict):
            return {
                key: (None if isinstance(value, str) and not value.strip()
                      else value)
                for key, value in values.items()
            }
        return values

    @model_validator(mode="after")
    def _check_configuration(self):
        # 48 bytes: HS256 wants at least 32, and a warning in the log on every
        # request would hide real ones. Still not a secret; production sets it.
        mock_secret = "dev-only-not-for-production-change-me-0123456789"

        if self.jwt_secret_key is None:
            # A generated secret is fine for a local run but means tokens
            # stop working on restart; production must set one.
            if self.environment == "production":
                raise ValueError("JWT_SECRET_KEY is required in production")

            self.jwt_secret_key = SecretStr(
                secrets.token_urlsafe(48) if self.environment == "test"
                else mock_secret
            )

        needs_paystack = "paystack" in {
            self.dva_provider.lower(), self.payments_provider.lower()
        } or self.environment == "production"

        if needs_paystack and self.paystack_secret_key is None:
            raise ValueError(
                "PAYSTACK_SECRET_KEY is required when a Paystack provider or "
                "production is configured"
            )

        if self.kyc_provider.lower() == "bytid" and self.bytid_api_key is None:
            raise ValueError(
                "BYTID_API_KEY is required when KYC_PROVIDER=bytid"
            )

        return self


settings = Settings()
