"""Startup validation for settings and dependencies.

Fail-fast (raise) conditions apply in staging/production only; development and
testing environments downgrade the same problems to loud warnings so local
iteration stays fast while the health endpoint still reports the truth.
"""

from app.core.config import settings
from app.core.logging_ import get_logger

logger = get_logger(__name__)

_REQUIRED_HTTP_SCHEMES = ("postgresql+asyncpg", "postgresql+psycopg")


def _is_managed_env() -> bool:
    return settings.app_env in ("staging", "production")


def _fail(message: str) -> None:
    if _is_managed_env():
        raise RuntimeError(message)
    logger.warning(message)


def validate_settings() -> None:
    """Structural validation of settings. Never logs key material."""

    for key in ("jwt_private_key", "jwt_public_key"):
        material = getattr(settings, key)
        if not material.strip():
            _fail(f"{key} is empty; the service will not sign/verify tokens")
            continue
        if "-----BEGIN" not in material:
            _fail(f"{key} does not look like PEM; token signing may fail at runtime")

    url = settings.database_url
    if not url.startswith(_REQUIRED_HTTP_SCHEMES):
        _fail(
            f"database_url scheme must be one of {_REQUIRED_HTTP_SCHEMES}; got prefix from {url.split(':', 1)[0]}"
        )

    if not settings.redis_url.startswith("redis"):
        _fail("redis_url must start with redis:// or rediss://")

    if not settings.celery_broker_url.startswith("redis"):
        _fail("celery_broker_url must start with redis:// or rediss://")

    missing_providers = []
    if not settings.termii_api_key:
        missing_providers.append("termii")
    if not (settings.twilio_account_sid and settings.twilio_auth_token):
        missing_providers.append("twilio")
    if not (settings.dojah_authorization and settings.dojah_app_id):
        missing_providers.append("dojah")
    if missing_providers:
        logger.warning(
            "Startup: provider keys missing (%s); OTP/KYC calls will fail at runtime",
            ", ".join(missing_providers),
        )

    if _is_managed_env() and not settings.sentry_dsn:
        logger.warning("Startup: sentry_dsn missing in %s environment", settings.app_env)

    if settings.app_env == "production" and settings.debug:
        # The profile validator already forces debug off; belt and braces.
        logger.warning("Startup: debug was enabled in production; forcing off")
        settings.debug = False

    logger.info(
        "Startup validation passed: env=%s debug=%s hsts=%s otp_console_echo=%s",
        settings.app_env,
        settings.debug,
        settings.security_hsts_enabled,
        settings.otp_console_echo,
    )
