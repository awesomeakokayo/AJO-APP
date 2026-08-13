"""Provider factory: the application depends on PaymentProvider (the protocol),
never on a concrete adapter. Console fallback is development-only and refuses
to run in managed environments (fail closed, per spec §68-69).
"""

from app.core.config import settings
from app.payments.constants import (
    PROVIDER_BANK_TRANSFER,
    PROVIDER_CONSOLE,
    PROVIDER_FLUTTERWAVE,
    PROVIDER_MONNIFY,
    PROVIDER_PAYSTACK,
)
from app.payments.exceptions import ProviderConfigurationError
from app.payments.providers.base import PaymentProvider
from app.payments.providers.bank_transfer import make_bank_transfer_provider
from app.payments.providers.console import make_console_provider
from app.payments.providers.flutterwave import make_flutterwave_provider
from app.payments.providers.monnify import make_monnify_provider
from app.payments.providers.paystack import make_paystack_provider


def is_managed_env() -> bool:
    return settings.app_env in ("staging", "production")


def get_payment_provider(provider: str) -> PaymentProvider:
    """Resolve a provider adapter, enforcing environment safety rules."""
    if provider == PROVIDER_PAYSTACK:
        return make_paystack_provider()
    if provider == PROVIDER_MONNIFY:
        return make_monnify_provider()
    if provider == PROVIDER_FLUTTERWAVE:
        return make_flutterwave_provider()
    if provider == PROVIDER_BANK_TRANSFER:
        return make_bank_transfer_provider()
    if provider == PROVIDER_CONSOLE:
        if is_managed_env():
            raise ProviderConfigurationError(
                detail="Console payment provider is not allowed outside development/testing"
            )
        return make_console_provider()
    raise ProviderConfigurationError(detail=f"Unsupported payment provider: {provider}")


def configured_providers() -> list[str]:
    """Providers whose credentials are present (used by the reconcile sweep)."""
    enabled: list[str] = []
    if settings.paystack_secret_key:
        enabled.append(PROVIDER_PAYSTACK)
    if settings.monnify_api_key and settings.monnify_secret_key:
        enabled.append(PROVIDER_MONNIFY)
    if settings.flutterwave_secret_key:
        enabled.append(PROVIDER_FLUTTERWAVE)
    if settings.bank_transfer_webhook_secret:
        enabled.append(PROVIDER_BANK_TRANSFER)
    return enabled
