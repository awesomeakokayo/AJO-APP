"""Outbox: transactional event persistence + drain worker.

Producers call `enqueue(session, event)` inside the same transaction as the
state change. The drain worker picks up unprocessed rows (batched, locked via
SELECT ... FOR UPDATE SKIP LOCKED) and publishes them to the in-process bus
(app.shared.events), where subscribers react.

Delivery is at-least-once: a row is only marked processed when every
subscriber for its event type completed. A failed delivery leaves the row
unprocessed with attempts/last_error recorded, so the next sweep retries it;
after `MAX_OUTBOX_ATTEMPTS` retries the event is dead-lettered (left
unprocessed, skipped by the sweep, counted in a warning log) for operator
attention instead of being silently dropped.

`drain_outbox_task` is the Celery beat target (every 5s); FastAPI also runs a
lightweight in-process drainer in non-production environments so local
development works without a worker.
"""

import asyncio
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_ import get_logger
from app.shared.events import DomainEvent, publish
from app.trust.models import OutboxEvent

logger = get_logger(__name__)

_BATCH_SIZE = 100
MAX_OUTBOX_ATTEMPTS = 25


async def enqueue(session: AsyncSession, event: DomainEvent) -> OutboxEvent:
    """Persist an event for reliable delivery. Idempotent by event_id."""
    row = await session.execute(select(OutboxEvent).where(OutboxEvent.event_id == event.event_id))
    existing = row.scalar_one_or_none()
    if existing:
        return existing

    outbox_row = OutboxEvent(
        event_id=event.event_id,
        event_type=event.type,
        version=event.version,
        user_id=event.user_id,
        correlation_id=event.correlation_id,
        actor=event.actor,
        source=event.source,
        reason=event.reason,
        payload=event.payload or {},
        metadata_=event.metadata or {},
        occurred_at=event.occurred_at,
        enqueued_at=datetime.now(timezone.utc),
    )
    session.add(outbox_row)
    await session.flush()
    return outbox_row


def _to_domain_event(row: OutboxEvent) -> DomainEvent:
    """Rebuild the in-memory envelope from a persisted row.

    DomainEvent.event_id is a string by contract; the outbox column is UUID,
    so the round-trip must normalize back to str. Without this, subscribers
    receive a uuid.UUID and idempotency lookups against String columns (e.g.
    processed_contribution_events) fail with an asyncpg DataError.
    """
    return DomainEvent(
        type=row.event_type,
        version=row.version,
        user_id=row.user_id,
        correlation_id=row.correlation_id,
        actor=row.actor,
        source=row.source,
        reason=row.reason,
        payload=row.payload,
        metadata=row.metadata_,
        event_id=str(row.event_id),
        occurred_at=row.occurred_at,
    )


async def drain_batch(session: AsyncSession, batch_size: int = _BATCH_SIZE) -> int:
    """Publish up to batch_size unprocessed events. Returns count processed.

    Rows are claimed with FOR UPDATE SKIP LOCKED so concurrent drainers never
    double-publish. A row is marked processed only when every subscriber
    completed; on failure the row keeps processed_at NULL with
    attempts/last_error recorded, so the next sweep retries it (at-least-once).
    Events beyond MAX_OUTBOX_ATTEMPTS are dead-lettered: skipped by the sweep
    and counted in a warning so operators can inspect last_error.
    """
    rows = await session.execute(
        select(OutboxEvent)
        .where(
            OutboxEvent.processed_at.is_(None),
            OutboxEvent.attempts < MAX_OUTBOX_ATTEMPTS,
        )
        .order_by(OutboxEvent.enqueued_at)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    events = list(rows.scalars())

    processed = 0
    for row in events:
        row.attempts += 1
        try:
            await publish(_to_domain_event(row))
            row.processed_at = datetime.now(timezone.utc)
            processed += 1
        except Exception as exc:
            row.last_error = f"{type(exc).__name__}: {exc}"
            logger.exception(
                "Outbox event %s (%s) failed on attempt %d",
                row.event_id,
                row.event_type,
                row.attempts,
            )

    dead_lettered = (
        await session.execute(
            select(func.count())
            .select_from(OutboxEvent)
            .where(
                OutboxEvent.processed_at.is_(None),
                OutboxEvent.attempts >= MAX_OUTBOX_ATTEMPTS,
            )
        )
    ).scalar()
    if dead_lettered:
        logger.warning(
            "Outbox: %d event(s) exceeded %d attempts and are dead-lettered "
            "(query outbox_events WHERE processed_at IS NULL AND attempts >= %d)",
            dead_lettered,
            MAX_OUTBOX_ATTEMPTS,
            MAX_OUTBOX_ATTEMPTS,
        )
    await session.flush()
    return processed


async def drain_loop(interval_seconds: float = 5.0) -> None:
    """In-process background drainer for non-production environments."""
    from app.db.base import async_session_factory

    logger.info("Outbox drainer loop started (interval %.1fs)", interval_seconds)
    while True:
        try:
            async with async_session_factory() as session:
                await drain_batch(session)
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Outbox drainer iteration failed")
        await asyncio.sleep(interval_seconds)


def drain_outbox_task() -> int:
    """Celery beat target: drains the outbox every 5 seconds.

    Runs under a loop-scoped engine: asyncpg connections are bound to the event
    loop that created them, and reusing the API-loop-owned pool from a Celery
    worker loop raises "attached to a different loop".
    """
    import asyncio
    from app.db.base import scoped_session

    async def _drain():
        async with scoped_session() as session:
            count = await drain_batch(session)
            await session.commit()
            return count

    try:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(_drain())
        finally:
            loop.close()
    except Exception as exc:
        logger.exception("Outbox drain task failed: %s", exc)
        raise
