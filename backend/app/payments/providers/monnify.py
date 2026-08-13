"""Monnify provider adapter (official Monnify API semantics).

- auth:       POST /api/v1/auth/login with Basic(apiKey:secretKey) -> accessToken
- initialize: POST /api/v2/transaction/init-transaction -> transactionReference
- verify:     GET  /api/v2/transaction/{transactionReference}
- webhook:    `monnify-signature` header: HMAC-SHA256 of the raw request body
              using the client secret key, base64-encoded
"""

import base64
import hashlib
import hmac
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime, timezone

from app.core.config import settings
from app.payments.exceptions import ProviderUnavailable, WebhookInvalidSignature
from app.payments.providers.base import (
    PaymentProvider,
    ProviderInitResult,
    ProviderRefundResult,
    ProviderTransactionState,
    ProviderVerification,
    WebhookEnvelope,
)
from app.payments.providers.http import get_json, post_json, provider_client

PROVIDER_NAME = "monnify"

_STATUS_PAID = "PAID"
_STATUS_PENDING = "PENDING"
_STATUS_FAILED = "FAILED"


class MonnifyProvider:
    """Monnify adapter. Requires api key + secret key in live mode."""

    provider_name = PROVIDER_NAME

    def __init__(self) -> None:
        self.base_url = settings.monnify_base_url.rstrip("/")
        self._token: str | None = None

    def _basic_auth(self) -> str:
        raw = f"{settings.monnify_api_key}:{settings.monnify_secret_key}".encode()
        return base64.b64encode(raw).decode()

    async def _access_token(self) -> str:
        if self._token:
            return self._token
        async with provider_client() as client:
            body = await post_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/api/v1/auth/login",
                headers={
                    "Authorization": f"Basic {self._basic_auth()}",
                    "Content-Type": "application/json",
                },
            )
        token = (body.get("responseBody") or {}).get("accessToken")
        if not token:
            raise ProviderUnavailable(detail="Monnify authentication returned no access token")
        self._token = token
        return token

    def _bearer(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}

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
        await self._access_token()
        payload = {
            "amount": _to_provider_amount(amount_minor, currency),
            "currencyCode": currency,
            "paymentReference": reference,
            "paymentDescription": purpose or "Ajo payment",
            "contractCode": settings.monnify_contract_code,
        }
        async with provider_client() as client:
            body = await post_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/api/v2/transaction/init-transaction",
                headers=self._bearer(),
                json=payload,
            )
        response_body = body.get("responseBody") or {}
        return ProviderInitResult(
            provider_reference=response_body.get("transactionReference") or reference,
            client_payload={
                "transactionReference": response_body.get("transactionReference") or reference,
                "checkoutUrl": response_body.get("checkoutUrl"),
            },
            request_metadata={"requestSuccessful": body.get("requestSuccessful")},
        )

    async def verify_payment(
        self, *, provider_reference: str, amount_minor: int, currency: str
    ) -> ProviderVerification:
        state = await self.get_transaction(provider_reference=provider_reference)
        return ProviderVerification(state=state)

    async def get_transaction(self, *, provider_reference: str) -> ProviderTransactionState:
        await self._access_token()
        async with provider_client() as client:
            body = await get_json(
                client,
                PROVIDER_NAME,
                f"{self.base_url}/api/v2/transaction/{provider_reference}",
                headers=self._bearer(),
            )
        response_body = body.get("responseBody") or {}
        payment_status = response_body.get("paymentStatus") or _STATUS_PENDING
        status = {
            _STATUS_PAID: "success",
            _STATUS_FAILED: "failed",
            _STATUS_PENDING: "pending",
        }.get(payment_status, payment_status.lower())
        return ProviderTransactionState(
            provider_reference=provider_reference,
            status=status,
            amount_minor=_to_minor(response_body.get("amount"), response_body.get("currencyCode")),
            currency=response_body.get("currencyCode"),
            paid_at=_parse_iso(response_body.get("paidOn")),
            raw_status=payment_status,
            metadata={
                "paymentMethod": response_body.get("paymentMethod"),
                "bankCode": response_body.get("bankCode"),
            },
        )

    async def refund_payment(
        self,
        *,
        provider_reference: str,
        amount_minor: int,
        currency: str,
        reason: str,
    ) -> ProviderRefundResult:
        # Monnify refunds flow through their dashboard/admin API; the public
        # API does not expose a self-service refund endpoint. Report the
        # refund as pending manual/ops handling rather than inventing an
        # endpoint that does not exist.
        return ProviderRefundResult(
            provider_refund_reference=None,
            status="pending_review",
            metadata={"provider": PROVIDER_NAME, "note": "Monnify refund requires ops action"},
        )

    async def verify_webhook(self, *, headers: dict[str, str], raw_body: bytes) -> WebhookEnvelope:
        provided = headers.get("monnify-signature", "")
        secret = settings.monnify_webhook_secret or settings.monnify_secret_key
        expected = base64.b64encode(
            hmac.new(secret.encode(), raw_body, hashlib.sha256).digest()
        ).decode()
        if not provided or not hmac.compare_digest(provided, expected):
            raise WebhookInvalidSignature()
        body = _safe_loads(raw_body)
        event = body.get("eventType", "")
        data = body.get("eventData") or {}
        status = data.get("paymentStatus") or ""
        return WebhookEnvelope(
            provider=PROVIDER_NAME,
            event_type=event,
            provider_event_id=str(data.get("transactionReference"))
            if data.get("transactionReference")
            else None,
            payment_reference=data.get("paymentReference"),
            provider_reference=data.get("transactionReference") or data.get("paymentReference"),
            amount_minor=_to_minor(
                data.get("amount"), data.get("currencyCode") or data.get("currency")
            ),
            currency=data.get("currencyCode") or data.get("currency"),
            status="success" if status == _STATUS_PAID else status.lower() if status else None,
            paid_at=_parse_iso(data.get("paidOn")),
            metadata={"eventDataKeys": sorted((data or {}).keys())},
        )


def _to_provider_amount(amount_minor: int, currency: str) -> str | int:
    """Serialize provider major units without ever passing through float."""
    if currency == "NGN":
        return format(Decimal(amount_minor) / Decimal(100), ".2f")
    return amount_minor


def _to_minor(amount, currency: str | None) -> int | None:
    if amount is None:
        return None
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if currency == "NGN":
        return int((value * Decimal(100)).to_integral_value(rounding=ROUND_HALF_UP))
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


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


def _safe_loads(raw_body: bytes) -> dict:
    import json

    try:
        return json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


def make_monnify_provider() -> PaymentProvider:
    return MonnifyProvider()
