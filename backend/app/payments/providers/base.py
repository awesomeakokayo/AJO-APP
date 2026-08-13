"""Payment provider contract: application depends on this, never on an adapter.

Canonical result shapes isolate provider response formats from the domain.
Adapters map provider semantics into these dataclasses; the payment services
only ever see the canonical shapes. Never store secrets or raw card data in
any of these shapes.
"""

import dataclasses  # noqa: F401  (kept: mirrors the dataclass contract docs)
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

from app.payments.exceptions import (
    ProviderAmountMismatch,
    ProviderCurrencyMismatch,
    ProviderPaymentReferenceMismatch,
    ProviderVerificationFailed,
)


@dataclass(frozen=True)
class ProviderInitResult:
    """Outcome of initialize_payment: how the client should proceed."""

    provider_reference: str
    # Client-facing payload (e.g. checkout URL, payment link, virtual account).
    client_payload: dict[str, Any] = field(default_factory=dict)
    # Safe request facts worth persisting (never secrets).
    request_metadata: dict[str, Any] = field(default_factory=dict)
    status: str = "created"


@dataclass(frozen=True)
class ProviderTransactionState:
    """Provider-side view of a payment used for verification & reconciliation."""

    provider_reference: str
    status: str  # provider's raw status string, preserved verbatim
    amount_minor: int | None = None
    currency: str | None = None
    paid_at: datetime | None = None
    raw_status: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def success(self) -> bool:
        return self.status == "success"


@dataclass(frozen=True)
class ProviderVerification:
    """Verification result after amount/currency/status checks."""

    state: ProviderTransactionState

    def verify_against(
        self,
        *,
        expected_amount_minor: int,
        expected_currency: str,
        expected_reference: str,
    ) -> ProviderTransactionState:
        """Enforce amount/currency/reference integrity against the intent."""
        if self.state.provider_reference != expected_reference:
            raise ProviderPaymentReferenceMismatch()
        if self.state.amount_minor is not None and self.state.amount_minor != expected_amount_minor:
            raise ProviderAmountMismatch(
                detail=(
                    f"Provider amount {self.state.amount_minor} != expected "
                    f"{expected_amount_minor}"
                )
            )
        if self.state.currency and self.state.currency != expected_currency:
            raise ProviderCurrencyMismatch(
                detail=f"Provider currency {self.state.currency} != expected {expected_currency}"
            )
        if not self.state.success:
            raise ProviderVerificationFailed(
                detail=f"Provider reports status '{self.state.status}', not success"
            )
        return self.state


@dataclass(frozen=True)
class ProviderRefundResult:
    """Outcome of refund_payment."""

    provider_refund_reference: str | None
    status: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WebhookEnvelope:
    """Canonical webhook facts after adapter-level signature verification.

    The adapter returns this only when the signature is valid; the webhook
    service persists it and drives financial processing from it.
    """

    provider: str
    event_type: str
    provider_event_id: str | None
    payment_reference: str | None
    provider_reference: str | None
    amount_minor: int | None = None
    currency: str | None = None
    status: str | None = None
    paid_at: datetime | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.paid_at is None:
            object.__setattr__(self, "paid_at", datetime.now(timezone.utc))


@runtime_checkable
class PaymentProvider(Protocol):
    """Application-facing contract every provider adapter implements."""

    provider_name: str

    async def initialize_payment(
        self,
        *,
        amount_minor: int,
        currency: str,
        reference: str,
        purpose: str | None = None,
        method_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProviderInitResult: ...

    async def verify_payment(
        self, *, provider_reference: str, amount_minor: int, currency: str
    ) -> ProviderVerification: ...

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState: ...

    async def refund_payment(
        self,
        *,
        provider_reference: str,
        amount_minor: int,
        currency: str,
        reason: str,
    ) -> ProviderRefundResult: ...

    async def verify_webhook(
        self, *, headers: dict[str, str], raw_body: bytes
    ) -> WebhookEnvelope: ...
