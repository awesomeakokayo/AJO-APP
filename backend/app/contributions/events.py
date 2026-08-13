"""Contribution domain events: canonical types + outbox publishing helper.

The Contribution Engine is an event producer. Every financially-significant
state change enqueues a versioned event through the shared outbox in the same
transaction as the change (at-least-once, idempotent consumers). Trust facts
(contribution.paid_early / paid_on_time / paid_late / missed / recovered /
circle.completed) are additionally recorded via app.trust.publish so the Trust
Engine can reweight automatically — the engine here only emits facts, it never
calculates a score.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_ import get_logger
from app.shared.events import DomainEvent
from app.trust.outbox import enqueue

logger = get_logger(__name__)

# --- Canonical (base) event types -------------------------------------------
EVENT_PLAN_CREATED = "contribution.plan_created"
EVENT_OBLIGATION_CREATED = "contribution.obligation_created"
EVENT_OBLIGATION_DUE = "contribution.obligation_due"
EVENT_OBLIGATION_GRACE = "contribution.obligation_grace"
EVENT_LATE = "contribution.late"
EVENT_MISSED = "contribution.missed"
EVENT_RECOVERED = "contribution.recovered"
EVENT_PAID = "contribution.paid"
EVENT_PAYMENT_MISMATCH = "contribution.payment_mismatch"
EVENT_PENALTY_APPLIED = "contribution.penalty_applied"
EVENT_PENALTY_WAIVED = "contribution.penalty_waived"
EVENT_CYCLE_STARTED = "contribution.cycle_started"
EVENT_CYCLE_COMPLETED = "contribution.cycle_completed"
EVENT_PAYOUT_ELIGIBLE = "payout.eligible"
EVENT_PAYOUT_INITIATED = "payout.initiated"
EVENT_PAYOUT_COMPLETED = "payout.completed"
EVENT_PAYOUT_FAILED = "payout.failed"
EVENT_CIRCLE_COMPLETED = "circle.completed"

VERSION_SUFFIX = ".v1"

ALL_CONTRIBUTION_EVENTS: tuple[str, ...] = (
    EVENT_PLAN_CREATED,
    EVENT_OBLIGATION_CREATED,
    EVENT_OBLIGATION_DUE,
    EVENT_OBLIGATION_GRACE,
    EVENT_LATE,
    EVENT_MISSED,
    EVENT_RECOVERED,
    EVENT_PAID,
    EVENT_PAYMENT_MISMATCH,
    EVENT_PENALTY_APPLIED,
    EVENT_PENALTY_WAIVED,
    EVENT_CYCLE_STARTED,
    EVENT_CYCLE_COMPLETED,
    EVENT_PAYOUT_ELIGIBLE,
    EVENT_PAYOUT_INITIATED,
    EVENT_PAYOUT_COMPLETED,
    EVENT_PAYOUT_FAILED,
    EVENT_CIRCLE_COMPLETED,
)


def event_type_with_version(base_type: str) -> str:
    """Return the versioned event type string the bus subscribes to."""
    return f"{base_type}{VERSION_SUFFIX}"


async def publish(
    session: AsyncSession,
    event_type: str,
    *,
    user_id: Any = None,
    actor: str = "system",
    reason: str | None = None,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> DomainEvent | None:
    """Build and enqueue a contribution DomainEvent in the producer's transaction."""
    event = DomainEvent.build(
        type=event_type,
        actor=actor,
        source="contributions",
        reason=reason,
        metadata=metadata,
        payload=payload,
        user_id=str(user_id) if user_id else None,
        correlation_id=correlation_id,
        version=1,
    )
    await enqueue(session, event)
    logger.debug("Enqueued contribution event %s", event.type)
    return event
