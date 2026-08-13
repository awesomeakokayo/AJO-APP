"""Paystack provider adapter (official Paystack API semantics).

- initialize: POST /transaction/initialize -> reference + authorization_url
- verify:     GET  /transaction/verify/{reference}
- lookup:     GET  /transaction/{id} (via get_transaction by reference)
- refund:     POST /refund (full refund by transaction reference)
- webhook:    HMAC-SHA512 of the raw body with the secret key,
              header `x-paystack-signature`
"""

import hashlib
import hmac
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

PROVIDER_NAME = "paystack"

# Paystack's own transaction status strings (preserved verbatim).
_STATUS_SUCCESS = "success"
_STATUS_PENDING = "pending"
_STATUS_FAILED = "failed"
_STATUS_ABANDONED = "abandoned"

# Webhook event types that indicate money moved.
SUCCESS_EVENTS = ("charge.success", "transfer.success")


def _auth_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.paystack_secret_key}",
        "Content-Type": "application/json",
    }


def _parse_paid_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


class PaystackProvider:
    """Paystack adapter. Requires paystack_secret_key in live mode."""

    provider_name = PROVIDER_NAME

    def __init__(self) -> None:
        self.base_url = settings.paystack_base_url.rstrip("/")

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
            "amount": amount_minor,
            "currency": currency,
            "reference": reference,
            "email": email,
            "metadata": {
                "purpose": purpose,
                "customer_reference": (metadata or {}).get("customer_reference"),
            },
        }
        async with provider_client() as client:
            body = await post_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/transaction/initialize",
                headers=_auth_headers(),
                json=payload,
            )
        data = body.get("data") or {}
        return ProviderInitResult(
            provider_reference=data.get("reference") or reference,
            client_payload={
                "authorization_url": data.get("authorization_url"),
                "reference": data.get("reference") or reference,
            },
            request_metadata={"status": body.get("status")},
        )

    async def verify_payment(
        self, *, provider_reference: str, amount_minor: int, currency: str
    ) -> ProviderVerification:
        state = await self.get_transaction(provider_reference=provider_reference)
        return ProviderVerification(state=state)

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState:
        async with provider_client() as client:
            body = await get_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/transaction/verify/{provider_reference}",
                headers=_auth_headers(),
            )
        data = body.get("data") or {}
        return ProviderTransactionState(
            provider_reference=provider_reference,
            status=data.get("status") or body.get("message", "unknown"),
            amount_minor=data.get("amount"),
            currency=data.get("currency"),
            paid_at=_parse_paid_at(data.get("paid_at")),
            raw_status=data.get("status"),
            metadata={"gateway_response": data.get("gateway_response")},
        )

    async def refund_payment(
        self,
        *,
        provider_reference: str,
        amount_minor: int,
        currency: str,
        reason: str,
    ) -> ProviderRefundResult:
        payload = {"transaction": provider_reference, "amount": amount_minor}
        async with provider_client() as client:
            body = await post_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/refund",
                headers=_auth_headers(),
                json=payload,
            )
        data = body.get("data") or {}
        return ProviderRefundResult(
            provider_refund_reference=data.get("reference"),
            status=body.get("status", "unknown"),
            metadata={"message": body.get("message")},
        )

    async def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> WebhookEnvelope:
        provided = headers.get("x-paystack-signature", "")
        expected = hmac.new(
            settings.paystack_secret_key.encode(), raw_body, hashlib.sha512
        ).hexdigest()
        if not provided or not hmac.compare_digest(provided, expected):
            raise WebhookInvalidSignature()
        body = _safe_loads(raw_body)
        event = body.get("event", "")
        data = body.get("data") or {}
        return WebhookEnvelope(
            provider=PROVIDER_NAME,
            event_type=event,
            provider_event_id=str(data.get("id")) if data.get("id") is not None else None,
            payment_reference=data.get("reference"),
            provider_reference=data.get("reference"),
            amount_minor=data.get("amount"),
            currency=data.get("currency"),
            status=data.get("status"),
            paid_at=_parse_paid_at(data.get("paid_at")),
            metadata={"success": event in SUCCESS_EVENTS},
        )


def _safe_loads(raw_body: bytes) -> dict:
    import json

    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


def make_paystack_provider() -> PaymentProvider:
    return PaystackProvider()
