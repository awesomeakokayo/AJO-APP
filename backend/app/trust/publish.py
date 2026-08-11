"""Publish helpers: write a TrustEvent ledger row and enqueue the matching
outbox event inside the producer's transaction.

Callers that only need a SecurityEvent (no trust delta) should keep using the
SecurityEvent model directly — this module is only for trust-affecting events.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_ import get_logger
from app.shared.events import DomainEvent
from app.trust.events import get_spec
from app.trust.outbox import enqueue
from app.users.models import TrustEvent

logger = get_logger(__name__)


async def record_and_enqueue(
    session: AsyncSession,
    event_type: str,
    *,
    user_id: UUID,
    actor: str = "system",
    source: str = "ajo",
    reason: str | None = None,
    related_entity_ref: str | None = None,
    metadata: dict | None = None,
    weight: Decimal | None = None,
) -> TrustEvent | None:
    """Persist a TrustEvent and enqueue its outbox event in one transaction.

    Returns the TrustEvent, or None when the event type does not affect trust.
    `weight` overrides the registry constant (used by admin overrides); the
    direction column is derived from its sign.
    """
    spec = get_spec(event_type)
    if spec is None or spec.category == "security_only":
        return None

    now = datetime.now(timezone.utc)
    if weight is None:
        weight = spec.weight

    direction = "increase" if weight > 0 else ("decrease" if weight < 0 else "increase")
    trust_event = TrustEvent(
        user_id=user_id,
        event_type=event_type,
        direction=direction,
        weight=float(weight),
        reason=reason,
        related_entity_ref=related_entity_ref,
        event_version=spec.version,
        source=source,
        correlation_id=None,  # filled below after id is assigned
        occurred_at=now,
        metadata_=json.dumps(metadata) if metadata else None,
    )
    session.add(trust_event)
    await session.flush()

    correlation_id = str(trust_event.id)
    trust_event.correlation_id = correlation_id

    event = DomainEvent.build(
        type=event_type,
        actor=actor,
        source=source,
        reason=reason,
        metadata=metadata,
        payload={
            "related_entity_ref": related_entity_ref,
            "weight": float(weight),
        },
        user_id=str(user_id),
        correlation_id=correlation_id,
        version=spec.version,
    )
    await enqueue(session, event)
    return trust_event
