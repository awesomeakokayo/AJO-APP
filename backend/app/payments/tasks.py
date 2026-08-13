"""Celery tasks for payments housekeeping.

Independent of API traffic: intent TTL expiry, webhook reprocessing (retries
left for operators after a crash), and the provider-day reconciliation sweep.
"""

from app.core.celery_app import celery_app
from app.core.logging_ import get_logger

logger = get_logger(__name__)


def _run_async(coro_factory):
    import asyncio

    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro_factory())
    finally:
        loop.close()


@celery_app.task(bind=True, max_retries=1, default_retry_delay=60)
def expire_due_payment_intents_task(self) -> int:
    """Expire intents past their TTL (scheduled every 15 minutes)."""

    async def _expire():
        from app.db.base import async_session_factory
        from app.payments.services.intents import expire_due_intents

        async with async_session_factory() as session:
            expired = await expire_due_intents(session)
            await session.commit()
            return len(expired)

    try:
        count = _run_async(_expire)
        logger.info("Expired %d due payment intents", count)
        return count
    except Exception as exc:
        logger.exception("Payment intent expiry failed")
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=1, default_retry_delay=60)
def process_pending_webhooks_task(self, limit: int = 100) -> int:
    """Reprocess webhook events still pending (crash recovery)."""

    from sqlalchemy import select

    from app.db.base import async_session_factory
    from app.payments.constants import WEBHOOK_PENDING
    from app.payments.models import WebhookEvent
    from app.payments.services.webhooks import process_webhook_event

    async def _process():
        async with async_session_factory() as session:
            rows = (
                (
                    await session.execute(
                        select(WebhookEvent)
                        .where(WebhookEvent.processing_status == WEBHOOK_PENDING)
                        .order_by(WebhookEvent.received_at.asc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
            event_ids = [row.id for row in rows]
            for event_id in event_ids:
                await process_webhook_event(session, webhook_event_id=event_id)
            await session.commit()
            return len(event_ids)

    try:
        count = _run_async(_process)
        logger.info("Processed %d pending webhook events", count)
        return count
    except Exception as exc:
        logger.exception("Pending webhook processing failed")
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=1, default_retry_delay=300)
def run_payment_reconciliation_task(self, provider: str | None = None) -> int:
    """Provider-day reconciliation sweep (nightly / on demand)."""

    async def _reconcile():
        from app.db.base import async_session_factory
        from app.payments.services.reconciliation import run_reconciliation

        async with async_session_factory() as session:
            run = await run_reconciliation(session, provider=provider, limit=500)
            await session.commit()
            return len(run.findings or [])

    try:
        findings = _run_async(_reconcile)
        logger.info("Reconciliation completed with %d findings", findings)
        return findings
    except Exception as exc:
        logger.exception("Payment reconciliation failed")
        raise self.retry(exc=exc)
