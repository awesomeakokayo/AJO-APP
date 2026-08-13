"""Bank-transfer rail adapter.

Bank transfer is a distinct payment rail, not a card provider: Ajo issues
virtual-account instructions (account number, bank code, account name), the
user transfers money, the provider detects the transfer and confirms via a
signed webhook. Phase 4 ships the internal rail:

- `internal`: deterministic instruction generation (no external provider).
  In test mode references are deterministic and webhooks are HMAC-signed with
  PAYMENT_BANK_TRANSFER_WEBHOOK_SECRET.
- Instructions are persisted as PaymentMethod(bank_transfer) rows by the
  payment method service; the adapter only *produces* them.

An intent is NEVER marked successful merely because instructions were
generated: only a verified, amount-matched transfer webhook moves money.
"""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone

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

PROVIDER_NAME = "bank_transfer"

_STATUS_PENDING = "pending"
_STATUS_SUCCESS = "success"
_STATUS_FAILED = "failed"


def _stable_reference(value: str) -> str:
    """Deterministic virtual account number (10 digits) from a reference."""
    digest = int(hashlib.sha256(value.encode()).hexdigest(), 16)
    return str(digest % 10_000_000_000).zfill(10)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BankTransferProvider:
    """Internal bank-transfer rail adapter."""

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
        account_number = _stable_reference(reference)
        expires_at = _utcnow() + timedelta(hours=settings.payment_intent_ttl_hours)
        instructions = {
            "account_number": account_number,
            "bank_code": "000",
            "account_name": "Ajo Virtual Account",
            "expires_at": expires_at.isoformat(),
            "provider": settings.bank_transfer_provider,
        }
        return ProviderInitResult(
            provider_reference=account_number,
            client_payload=instructions,
            request_metadata={"rail": "bank_transfer", "provider": settings.bank_transfer_provider},
        )

    async def verify_payment(
        self, *, provider_reference: str, amount_minor: int, currency: str
    ) -> ProviderVerification:
        # Verification happens through the signed webhook; a lookup with no
        # webhook record is by definition still pending.
        return ProviderVerification(
            state=ProviderTransactionState(
                provider_reference=provider_reference,
                status=_STATUS_PENDING,
                raw_status=_STATUS_PENDING,
            )
        )

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState:
        return ProviderTransactionState(
            provider_reference=provider_reference,
            status=_STATUS_PENDING,
            raw_status=_STATUS_PENDING,
        )

    async def refund_payment(
        self,
        *,
        provider_reference: str,
        amount_minor: int,
        currency: str,
        reason: str,
    ) -> ProviderRefundResult:
        # Refunding an inbound bank transfer is an ops action (reverse
        # transfer). Report as pending_review; the refund service keeps the
        # refund in `requested` until an operator confirms.
        return ProviderRefundResult(
            provider_refund_reference=None,
            status="pending_review",
            metadata={"rail": "bank_transfer", "note": "Reverse transfer requires ops action"},
        )

    async def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> WebhookEnvelope:
        provided = headers.get("x-ajo-signature", "")
        secret = settings.bank_transfer_webhook_secret
        if not secret:
            raise WebhookInvalidSignature(detail="Bank-transfer webhook secret not configured")
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not provided or not hmac.compare_digest(provided, expected):
            raise WebhookInvalidSignature()
        body = _safe_loads(raw_body)
        account_number = body.get("account_number")
        reference = body.get("reference") or account_number
        status = body.get("status") or ""
        return WebhookEnvelope(
            provider=PROVIDER_NAME,
            event_type=body.get("event_type") or "transfer.confirmed",
            provider_event_id=str(body.get("provider_event_id"))
            if body.get("provider_event_id")
            else None,
            payment_reference=reference,
            provider_reference=reference,
            amount_minor=body.get("amount_minor") or body.get("amount"),
            currency=(body.get("currency") or "NGN").upper(),
            status="success" if status == _STATUS_SUCCESS else status,
            paid_at=_parse_iso(body.get("paid_at")),
            metadata={"account_number": account_number},
        )


def _safe_loads(raw_body: bytes) -> dict:
    import json

    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except ValueError:
        return None


def make_bank_transfer_provider() -> PaymentProvider:
    return BankTransferProvider()
