"""Payments domain events: canonical types + outbox publishing helper.

Payments is an event producer. State changes enqueue versioned events through
the shared outbox (app.trust.outbox.enqueue) in the same transaction as the
state change, so no event is lost on crash and delivery is at-least-once with
idempotent consumers. Events carry stable identifiers and correlation IDs and
never carry secrets (no PIN, no credentials, no raw card data).
"""

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_ import get_logger
from app.shared.events import DomainEvent
from app.trust.outbox import enqueue

logger = get_logger(__name__)

# --- Canonical (base) event types -------------------------------------------
EVENT_INTENT_CREATED = "payment.intent_created"
EVENT_ATTEMPT_CREATED = "payment.attempt_created"
EVENT_PROCESSING = "payment.processing"
EVENT_SUCCEEDED = "payment.succeeded"
EVENT_FAILED = "payment.failed"
EVENT_EXPIRED = "payment.expired"
EVENT_CANCELLED = "payment.cancelled"
EVENT_REFUND_REQUESTED = "payment.refund_requested"
EVENT_REFUNDED = "payment.refunded"
EVENT_REVERSED = "payment.reversed"
EVENT_WEBHOOK_RECEIVED = "payment.webhook_received"
EVENT_WEBHOOK_FAILED = "payment.webhook_failed"
EVENT_RECONCILIATION_MISMATCH = "payment.reconciliation_mismatch"

VERSION_SUFFIX = ".v1"

ALL_PAYMENT_EVENTS: tuple[str, ...] = (
    EVENT_INTENT_CREATED,
    EVENT_ATTEMPT_CREATED,
    EVENT_PROCESSING,
    EVENT_SUCCEEDED,
    EVENT_FAILED,
    EVENT_EXPIRED,
    EVENT_CANCELLED,
    EVENT_REFUND_REQUESTED,
    EVENT_REFUNDED,
    EVENT_REVERSED,
    EVENT_WEBHOOK_RECEIVED,
    EVENT_WEBHOOK_FAILED,
    EVENT_RECONCILIATION_MISMATCH,
)


def event_type_with_version(base_type: str) -> str:
    """Return the versioned event type string the bus subscribes to."""
    return f"{base_type}{VERSION_SUFFIX}"


async def publish_payment_event(
    session: AsyncSession,
    event_type: str,
    *,
    user_id: UUID | None = None,
    actor: str = "system",
    source: str = "payments",
    reason: str | None = None,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> DomainEvent | None:
    """Build and enqueue a payment DomainEvent in the producer's transaction."""
    event = DomainEvent.build(
        type=event_type,
        actor=actor,
        source=source,
        reason=reason,
        metadata=metadata,
        payload=payload,
        user_id=str(user_id) if user_id else None,
        correlation_id=correlation_id,
        version=1,
    )
    await enqueue(session, event)
    logger.debug("Enqueued payment event %s", event.type)
    return event


def payment_payload(
    *,
    payment_id: UUID | None = None,
    payment_intent_id: UUID | None = None,
    payment_attempt_id: UUID | None = None,
    user_id: UUID | None = None,
    wallet_id: UUID | None = None,
    provider: str | None = None,
    provider_reference: str | None = None,
    amount_minor: int | None = None,
    currency: str | None = None,
    correlation_id: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Build the canonical stable-identifier payload shared by payment events."""
    return {
        "payment_id": str(payment_id) if payment_id else None,
        "payment_intent_id": str(payment_intent_id) if payment_intent_id else None,
        "payment_attempt_id": str(payment_attempt_id) if payment_attempt_id else None,
        "user_id": str(user_id) if user_id else None,
        "wallet_id": str(wallet_id) if wallet_id else None,
        "provider": provider,
        "provider_reference": provider_reference,
        "amount": amount_minor,
        "currency": currency,
        "occurred_at": None,
        "correlation_id": correlation_id,
        "status": status,
    }
