import pathlib

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    app_name: str = "Ajo Auth Backend"
    app_env: str = Field(
        default="development", pattern="^(development|testing|staging|production)$"
    )
    debug: bool = False

    database_url: str = Field(
        default="postgresql+asyncpg://postgres:postgres@localhost:5432/ajo_auth"
    )
    database_url_sync: str = Field(default="postgresql://postgres:postgres@localhost:5432/ajo_auth")

    redis_url: str = Field(default="redis://localhost:6379/0")

    jwt_private_key: str = Field(default="")
    jwt_public_key: str = Field(default="")
    jwt_algorithm: str = "RS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 30

    argon2_memory_cost: int = 65536
    argon2_time_cost: int = 3
    argon2_parallelism: int = 1
    argon2_hash_len: int = 32
    argon2_salt_len: int = 16

    rate_limit_login_per_ip: int = 10
    rate_limit_login_per_account: int = 5
    rate_limit_otp_per_ip: int = 5
    rate_limit_otp_per_account: int = 3
    rate_limit_window_seconds: int = 300

    account_lockout_threshold: int = 5
    account_lockout_base_seconds: int = 60
    account_lockout_max_seconds: int = 3600

    otp_length: int = 6
    otp_ttl_seconds: int = 300

    cors_origins: list[str] = Field(default=["http://localhost:3000"])
    cors_allow_credentials: bool = True

    log_level: str = "INFO"

    security_hsts_enabled: bool = False
    otp_console_echo: bool = True

    termii_api_key: str = Field(default="")
    termii_api_url: str = "https://api.termii.com"
    termii_sender_id: str = "AjoApp"
    termii_channel: str = "generic"

    twilio_account_sid: str = Field(default="")
    twilio_auth_token: str = Field(default="")
    twilio_verify_service_sid: str = Field(default="")

    # --- Email delivery (auth verification OTP, PIN reset) ------------------
    # SMTP transport for OTPs delivered to email addresses. Empty smtp_host
    # selects the console-echo fallback (development/tests); configure smtp_*
    # to send real mail. Additive like the SMS providers — never required.
    smtp_host: str = Field(default="")
    smtp_port: int = 587
    smtp_username: str = Field(default="")
    smtp_password: str = Field(default="")
    smtp_from_email: str = Field(default="")
    smtp_use_tls: bool = True

    dojah_app_id: str = Field(default="")
    dojah_authorization: str = Field(default="")
    dojah_api_url: str = "https://api.dojah.io/api/v1"

    sentry_dsn: str = Field(default="")
    sentry_environment: str = "development"

    celery_broker_url: str = Field(default="redis://localhost:6379/1")
    celery_result_backend: str = Field(default="redis://localhost:6379/2")

    storage_provider: str = "s3"
    storage_bucket: str = "ajo-uploads"
    storage_region: str = "us-east-1"
    storage_access_key: str = Field(default="")
    storage_secret_key: str = Field(default="")
    storage_endpoint_url: str = Field(default="")

    # --- Payments (Phase 4) -----------------------------------------------
    # payment_provider_mode: "test" allows the console provider and non-live
    # adapters; "live" requires real provider credentials and refuses to start
    # with a console fallback (production safety).
    payment_provider_mode: str = Field(default="test", pattern="^(test|live)$")
    payment_intent_ttl_hours: int = 24
    payment_verify_timeout_seconds: int = 30
    payment_webhook_rate_limit_per_ip: int = 60
    payment_rate_limit_window_seconds: int = 60

    paystack_secret_key: str = Field(default="")
    paystack_public_key: str = Field(default="")
    paystack_base_url: str = "https://api.paystack.co"
    paystack_webhook_secret: str = Field(default="")

    monnify_api_key: str = Field(default="")
    monnify_secret_key: str = Field(default="")
    monnify_contract_code: str = Field(default="")
    monnify_base_url: str = "https://api.monnify.com"
    monnify_webhook_secret: str = Field(default="")

    flutterwave_secret_key: str = Field(default="")
    flutterwave_public_key: str = Field(default="")
    flutterwave_base_url: str = "https://api.flutterwave.com/v3"
    flutterwave_webhook_secret: str = Field(default="")

    bank_transfer_webhook_secret: str = Field(default="")
    bank_transfer_provider: str = "internal"

    # --- Contributions (Phase 5) -------------------------------------------
    # Penalty policy is product configuration, deliberately NOT hardcoded.
    # Values are decimal major units (e.g. "500.00" = ₦500). A value of "0"
    # disables that penalty type. Both may be tuned without a migration.
    contribution_penalty_late_amount: str = Field(default="500.00")
    contribution_penalty_missed_amount: str = Field(default="1000.00")

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    @model_validator(mode="after")
    def _apply_env_profile(self) -> "Settings":
        if self.app_env == "production":
            self.debug = False
            self.security_hsts_enabled = True
            self.otp_console_echo = False
        elif self.app_env == "staging":
            self.otp_console_echo = False
        return self

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        base = pathlib.Path(__file__).resolve().parent.parent.parent
        if not self.jwt_private_key:
            pem = base / "jwt_private.pem"
            if pem.exists():
                self.jwt_private_key = pem.read_text().strip()
        if not self.jwt_public_key:
            pem = base / "jwt_public.pem"
            if pem.exists():
                self.jwt_public_key = pem.read_text().strip()


settings = Settings()
