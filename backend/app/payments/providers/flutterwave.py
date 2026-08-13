"""Flutterwave provider adapter (official Flutterwave v3 API semantics).

- initialize: POST /payments -> data.link (payment link)
- verify:     GET  /transactions/verify_by_reference?tx_ref=...
- lookup:     GET  /transactions/{id} via provider reference metadata
- refund:     POST /transactions/{id}/refund
- webhook:    `verif-hash` header must equal the configured webhook secret
              (Flutterwave's documented scheme)
"""

import hmac
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime, timezone

from app.core.config import settings
from app.payments.exceptions import WebhookInvalidSignature
from app.payments.providers.base import (
    PaymentProvider,
    ProviderInitResult,
    ProviderRefundResult,
    ProviderTransactionState,
    ProviderVerification,
    WebhookEnvelope,
)
from app.payments.providers.http import get_json, post_json, provider_client

PROVIDER_NAME = "flutterwave"

_STATUS_SUCCESS = "successful"


def _auth_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.flutterwave_secret_key}",
        "Content-Type": "application/json",
    }


def _parse_created_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


class FlutterwaveProvider:
    """Flutterwave adapter. Requires flutterwave_secret_key in live mode."""

    provider_name = PROVIDER_NAME

    def __init__(self) -> None:
        self.base_url = settings.flutterwave_base_url.rstrip("/")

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
        email = (metadata or {}).get("email") or "payment@ajo.local"
        payload = {
            "tx_ref": reference,
            "amount": _to_provider_amount(amount_minor, currency),
            "currency": currency,
            "customer": {"email": email},
            "payment_options": "card",
            "meta": {
                "purpose": purpose,
                "customer_reference": (metadata or {}).get("customer_reference"),
            },
        }
        async with provider_client() as client:
            body = await post_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/payments",
                headers=_auth_headers(),
                json=payload,
            )
        data = body.get("data") or {}
        return ProviderInitResult(
            provider_reference=data.get("tx_ref") or reference,
            client_payload={"link": data.get("link"), "tx_ref": data.get("tx_ref") or reference},
            request_metadata={"status": body.get("status"), "message": body.get("message")},
        )

    async def verify_payment(
        self, *, provider_reference: str, amount_minor: int, currency: str
    ) -> ProviderVerification:
        async with provider_client() as client:
            body = await get_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/transactions/verify_by_reference",
                headers=_auth_headers(),
                params={"tx_ref": provider_reference},
            )
        data = body.get("data") or {}
        return ProviderVerification(
            state=ProviderTransactionState(
                provider_reference=provider_reference,
                status=data.get("status") or body.get("message", "unknown"),
                amount_minor=_to_minor(data.get("amount"), data.get("currency")),
                currency=data.get("currency"),
                paid_at=_parse_created_at(data.get("created_at")),
                raw_status=data.get("status"),
                metadata={"transaction_id": data.get("id")},
            )
        )

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState:
        # Reuse the verify_by_reference endpoint: it returns the full
        # transaction record keyed by tx_ref without requiring the numeric id.
        return (
            await self.verify_payment(
                provider_reference=provider_reference, amount_minor=0, currency=""
            )
        ).state

    async def refund_payment(
        self,
        *,
        provider_reference: str,
        amount_minor: int,
        currency: str,
        reason: str,
    ) -> ProviderRefundResult:
        tx = await self.get_transaction(provider_reference=provider_reference)
        transaction_id = (tx.metadata or {}).get("transaction_id")
        if transaction_id is None:
            return ProviderRefundResult(
                provider_refund_reference=None, status="unavailable", metadata={}
            )
        async with provider_client() as client:
            body = await post_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/transactions/{transaction_id}/refund",
                headers=_auth_headers(),
                json={"amount": _to_provider_amount(amount_minor, currency), "comment": reason},
            )
        data = body.get("data") or {}
        return ProviderRefundResult(
            provider_refund_reference=data.get("id") is not None and str(data.get("id")) or None,
            status=body.get("status", "unknown"),
            metadata={"message": body.get("message")},
        )

    async def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> WebhookEnvelope:
        provided = headers.get("verif-hash", "")
        expected = settings.flutterwave_webhook_secret
        if not expected or not provided or not hmac.compare_digest(provided, expected):
            raise WebhookInvalidSignature()
        body = _safe_loads(raw_body)
        data = body.get("data") or {}
        tx_ref = data.get("tx_ref") or data.get("txRef")
        return WebhookEnvelope(
            provider=PROVIDER_NAME,
            event_type=body.get("event", ""),
            provider_event_id=str(data.get("id")) if data.get("id") is not None else None,
            payment_reference=tx_ref,
            provider_reference=tx_ref,
            amount_minor=_to_minor(data.get("amount"), data.get("currency")),
            currency=data.get("currency"),
            status=data.get("status"),
            paid_at=_parse_created_at(data.get("created_at")),
            metadata={"success": (data.get("status") or "").lower() == "successful"},
        )


def _to_provider_amount(amount_minor: int, currency: str) -> str | int:
    """Serialize provider major units without ever passing through float."""
    if currency == "NGN":
        return format(Decimal(amount_minor) / Decimal(100), ".2f")
    return amount_minor


def _to_minor(amount, currency: str | None) -> int | None:
    """Flutterwave v3 returns major-unit floats; convert to minor units."""
    if amount is None:
        return None
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if currency == "NGN":
        return int((value * Decimal(100)).to_integral_value(rounding=ROUND_HALF_UP))
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _safe_loads(raw_body: bytes) -> dict:
    import json

    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


def make_flutterwave_provider() -> PaymentProvider:
    return FlutterwaveProvider()
