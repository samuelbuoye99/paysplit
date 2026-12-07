from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    @field_validator(
        "resend_api_key", "internal_job_key", "paystack_webhook_secret",
        mode="before",
    )
    @classmethod
    def blank_means_unset(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    database_url: SecretStr

    jwt_secret_key: SecretStr
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    bytid_api_key: SecretStr
    paystack_secret_key: SecretStr
    paystack_webhook_secret: SecretStr | None = None
    dva_provider: str = "paystack"

    # App behaviour
    environment: str = "development"
    app_base_url: str = "http://localhost:3000"
    refresh_token_expire_days: int = 7

    # Email (Resend). If no key is set, emails are logged instead of sent.
    resend_api_key: SecretStr | None = None
    mail_from: str = "PaySplit <onboarding@resend.dev>"

    # Scheduler / cron
    enable_scheduler: bool = False
    internal_job_key: SecretStr | None = None

    # Tiered disbursement limits per day, in kobo
    tier1_daily_limit: int = 10_000_000       # 100,000 NGN
    tier2_daily_limit: int = 500_000_000      # 5,000,000 NGN


settings = Settings()