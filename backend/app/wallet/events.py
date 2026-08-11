"""Wallet domain events: canonical types + outbox publishing helper.

The wallet is an event producer only. State changes publish events through
the shared outbox (app.trust.outbox.enqueue) so they persist in the same
transaction as the state change and reach the in-process bus reliably via the
drain worker. The wallet never *reacts* to business events, and it performs no
trust calculations: scoring rules live in the trust engine, which subscribes
to these financial events independently.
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
EVENT_WALLET_CREATED = "wallet.created"
EVENT_WALLET_LOCKED = "wallet.locked"
EVENT_WALLET_UNLOCKED = "wallet.unlocked"
EVENT_WALLET_CLOSED = "wallet.closed"

EVENT_WALLET_CREDITED = "wallet.credited"
EVENT_WALLET_DEBITED = "wallet.debited"

EVENT_TRANSACTION_POSTED = "transaction.posted"
EVENT_TRANSACTION_FAILED = "transaction.failed"
EVENT_TRANSACTION_CANCELLED = "transaction.cancelled"
EVENT_TRANSACTION_REVERSED = "transaction.reversed"

EVENT_FUNDS_HELD = "funds.held"
EVENT_HOLD_CAPTURED = "hold.captured"
EVENT_HOLD_RELEASED = "hold.released"
EVENT_HOLD_EXPIRED = "hold.expired"
EVENT_HOLD_CANCELLED = "hold.cancelled"

EVENT_SETTLEMENT_CREATED = "settlement.created"
EVENT_SETTLEMENT_COMPLETED = "settlement.completed"
EVENT_SETTLEMENT_FAILED = "settlement.failed"
EVENT_SETTLEMENT_REVERSED = "settlement.reversed"

# Event version suffix the outbox subscribes to in production.
VERSION_SUFFIX = ".v1"

# All wallet event types, used for subscriber registration/docs.
ALL_WALLET_EVENTS: tuple[str, ...] = (
    EVENT_WALLET_CREATED,
    EVENT_WALLET_LOCKED,
    EVENT_WALLET_UNLOCKED,
    EVENT_WALLET_CLOSED,
    EVENT_WALLET_CREDITED,
    EVENT_WALLET_DEBITED,
    EVENT_TRANSACTION_POSTED,
    EVENT_TRANSACTION_FAILED,
    EVENT_TRANSACTION_CANCELLED,
    EVENT_TRANSACTION_REVERSED,
    EVENT_FUNDS_HELD,
    EVENT_HOLD_CAPTURED,
    EVENT_HOLD_RELEASED,
    EVENT_HOLD_EXPIRED,
    EVENT_HOLD_CANCELLED,
    EVENT_SETTLEMENT_CREATED,
    EVENT_SETTLEMENT_COMPLETED,
    EVENT_SETTLEMENT_FAILED,
    EVENT_SETTLEMENT_REVERSED,
)


def event_type_with_version(base_type: str) -> str:
    """Return the versioned event type string the bus subscribes to."""
    return f"{base_type}{VERSION_SUFFIX}"


async def publish_wallet_event(
    session: AsyncSession,
    event_type: str,
    *,
    user_id: UUID | None = None,
    actor: str = "system",
    source: str = "wallet",
    reason: str | None = None,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
) -> DomainEvent | None:
    """Build and enqueue a wallet DomainEvent in the producer's transaction."""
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
    logger.debug("Enqueued wallet event %s", event.type)
    return event


def metadata_for_json(metadata: dict[str, Any] | None) -> str | None:
    """Serialize metadata for WalletAudit detail columns."""
    if metadata is None:
        return None
    return json.dumps(metadata, default=str)
