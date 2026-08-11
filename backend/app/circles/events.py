"""Circles domain events: canonical types + outbox publishing helper.

Circles is an event producer only. It publishes state-change events through
the shared outbox (app.trust.outbox.enqueue) so they are persisted in the
same transaction as the state change and delivered reliably to the in-process
bus by the drain worker. Circles subscribes to *no* business events: any
reaction (trust scoring, notifications) lives in other modules.

Trust scoring integration (later): to make circle behaviour influence a
member's trust index, add matching specs to app.trust.events (e.g.
"contribution.late", "circle.abandoned") and let the trust subscriber react to
the types declared below. No change is needed in this module.
"""

import json
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_ import get_logger
from app.shared.events import DomainEvent
from app.trust.outbox import enqueue

logger = get_logger(__name__)

# --- Canonical (base) event types -------------------------------------------
EVENT_CIRCLE_CREATED = "circle.created"
EVENT_CIRCLE_EDITED = "circle.edited"
EVENT_CIRCLE_CANCELLED = "circle.cancelled"
EVENT_CIRCLE_ACTIVATED = "circle.activated"
EVENT_CIRCLE_COMPLETED = "circle.completed"
EVENT_CIRCLE_ARCHIVED = "circle.archived"

EVENT_INVITATION_GENERATED = "invitation.generated"
EVENT_JOIN_REQUESTED = "join.requested"
EVENT_JOIN_APPROVED = "join.approved"
EVENT_JOIN_REJECTED = "join.rejected"
EVENT_JOIN_WAITLISTED = "join.waitlisted"

EVENT_MEMBER_JOINED = "member.joined"
EVENT_MEMBER_REMOVED = "member.removed"

EVENT_EXIT_REQUESTED = "exit.requested"
EVENT_EXIT_APPROVED = "exit.approved"
EVENT_EXIT_REJECTED = "exit.rejected"

EVENT_RULES_PUBLISHED = "rules.published"

# Event version suffix the outbox subscribes to in production.
VERSION_SUFFIX = ".v1"

# All circle event types, used for subscriber registration/docs.
ALL_CIRCLE_EVENTS: tuple[str, ...] = (
    EVENT_CIRCLE_CREATED,
    EVENT_CIRCLE_EDITED,
    EVENT_CIRCLE_CANCELLED,
    EVENT_CIRCLE_ACTIVATED,
    EVENT_CIRCLE_COMPLETED,
    EVENT_CIRCLE_ARCHIVED,
    EVENT_INVITATION_GENERATED,
    EVENT_JOIN_REQUESTED,
    EVENT_JOIN_APPROVED,
    EVENT_JOIN_REJECTED,
    EVENT_JOIN_WAITLISTED,
    EVENT_MEMBER_JOINED,
    EVENT_MEMBER_REMOVED,
    EVENT_EXIT_REQUESTED,
    EVENT_EXIT_APPROVED,
    EVENT_EXIT_REJECTED,
    EVENT_RULES_PUBLISHED,
)


def event_type_with_version(base_type: str) -> str:
    """Return the versioned event type string the bus subscribes to."""
    return f"{base_type}{VERSION_SUFFIX}"


async def publish_circle_event(
    session: AsyncSession,
    event_type: str,
    *,
    user_id: UUID | None = None,
    actor: str = "system",
    source: str = "circles",
    reason: str | None = None,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> DomainEvent | None:
    """Build and enqueue a circles DomainEvent in the producer's transaction."""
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
    logger.debug("Enqueued circle event %s", event.type)
    return event


def metadata_for_json(metadata: dict[str, Any] | None) -> str | None:
    """Serialize metadata for CircleActivity/CircleAudit detail columns."""
    if metadata is None:
        return None
    return json.dumps(metadata, default=str)
