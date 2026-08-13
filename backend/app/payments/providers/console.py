"""Console/test payment provider for local development and deterministic tests.

This provider NEVER claims real money was processed: every reference carries a
`console:` prefix and the factory refuses to return it outside development and
testing environments. In production, a missing/incomplete provider
configuration fails closed at startup (see app.core.startup).

Simulation modes are driven by `metadata["mode"]`:
    success (default)  -> initialize ok, verify ok
    fail               -> verify reports 'failed'
    pending            -> verify reports 'pending' (stays unknown)
    timeout            -> ProviderUnavailable on initialize/verify
    refund_ok          -> refunds succeed
    refund_fail        -> refunds fail
"""

import uuid
from datetime import datetime, timezone

from app.payments.exceptions import ProviderUnavailable
from app.payments.providers.base import (
    PaymentProvider,
    ProviderInitResult,
    ProviderRefundResult,
    ProviderTransactionState,
    ProviderVerification,
    WebhookEnvelope,
)

PROVIDER_NAME = "console"


def _mode(metadata: dict | None) -> str:
    return (metadata or {}).get("mode", "success")


class ConsolePaymentProvider:
    """Deterministic in-process provider. Development/testing only."""

    provider_name = PROVIDER_NAME

    async def initialize_payment(
        self,
        *,
        amount_minor: int,
        currency: str,
        reference: str,
        purpose: str | None = None,
        method_type: str | None = None,
        metadata: dict | None = None,
    ) -> ProviderInitResult:
        mode = _mode(metadata)
        if mode == "timeout":
            raise ProviderUnavailable(detail="Console provider simulated timeout")
        # Embed the simulation mode into the reference so downstream calls
        # (verify / refund / get_transaction) can recover it. Success mode is
        # left implicit to keep the common reference format short.
        mode_prefix = f"{mode}:" if mode != "success" else ""
        provider_reference = f"console:{mode_prefix}{reference}:{uuid.uuid4().hex[:8]}"
        return ProviderInitResult(
            provider_reference=provider_reference,
            client_payload={
                "checkout_url": f"https://console.ajo.local/checkout/{provider_reference}",
                "reference": provider_reference,
                "mode": mode,
                "test_mode": True,
            },
            request_metadata={"mode": mode, "test_mode": True},
        )

    async def verify_payment(
        self, *, provider_reference: str, amount_minor: int, currency: str
    ) -> ProviderVerification:
        if provider_reference.startswith("console:timeout") or "timeout" in provider_reference:
            raise ProviderUnavailable(detail="Console provider simulated timeout")
        mode = _extract_mode(provider_reference)
        status = {"fail": "failed", "pending": "pending"}.get(mode, "success")
        return ProviderVerification(
            state=ProviderTransactionState(
                provider_reference=provider_reference,
                status=status,
                amount_minor=amount_minor,
                currency=currency,
                paid_at=datetime.now(timezone.utc),
                raw_status=status,
                metadata={"test_mode": True, "mode": mode},
            )
        )

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState:
        # Reconciliation path: the console provider holds no independent
        # amount/currency truth, so those fields are left unknown (None) and
        # reconciliation skips the amount/currency checks for it.
        mode = _extract_mode(provider_reference)
        if mode == "timeout":
            raise ProviderUnavailable(detail="Console provider simulated timeout")
        status = {"fail": "failed", "pending": "pending"}.get(mode, "success")
        return ProviderTransactionState(
            provider_reference=provider_reference,
            status=status,
            amount_minor=None,
            currency=None,
            raw_status=status,
            metadata={"test_mode": True, "mode": mode},
        )

    async def refund_payment(
        self,
        *,
        provider_reference: str,
        amount_minor: int,
        currency: str,
        reason: str,
    ) -> ProviderRefundResult:
        mode = _extract_mode(provider_reference)
        if mode == "refund_fail":
            return ProviderRefundResult(
                provider_refund_reference=None, status="failed", metadata={"test_mode": True}
            )
        return ProviderRefundResult(
            provider_refund_reference=f"console-refund:{uuid.uuid4().hex[:8]}",
            status="success",
            metadata={"test_mode": True},
        )

    async def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> WebhookEnvelope:
        # The console provider accepts any body (development tool); the
        # envelope is built from the simulated payload.
        body = _safe_loads(raw_body)
        provider_reference = body.get("provider_reference") or f"console:{uuid.uuid4().hex[:8]}"
        return WebhookEnvelope(
            provider=PROVIDER_NAME,
            event_type=body.get("event_type") or "console.success",
            provider_event_id=str(body.get("provider_event_id"))
            if body.get("provider_event_id")
            else uuid.uuid4().hex,
            payment_reference=body.get("payment_reference"),
            provider_reference=provider_reference,
            amount_minor=body.get("amount_minor"),
            currency=(body.get("currency") or "NGN").upper(),
            status=body.get("status") or "success",
            paid_at=datetime.now(timezone.utc),
            metadata={"test_mode": True},
        )


def _extract_mode(provider_reference: str) -> str:
    parts = provider_reference.split(":")
    return (
        parts[1]
        if len(parts) > 1 and parts[1] in ("fail", "pending", "timeout", "refund_fail")
        else "success"
    )


def _safe_loads(raw_body: bytes) -> dict:
    import json

    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


def make_console_provider() -> PaymentProvider:
    return ConsolePaymentProvider()
