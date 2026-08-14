"""Celery tasks for wallet housekeeping."""

from app.core.celery_app import celery_app
from app.core.logging_ import get_logger

logger = get_logger(__name__)


@celery_app.task
def expire_stale_holds_task(limit: int = 500) -> int:
    """Expire every active hold past its expires_at.

    Scheduled every 5 minutes via beat. This is what bounds the lifetime of
    holds on blocked payouts: when a payout cannot complete (an obligation
    went missed/cancelled), the paid members' holds stay active until this
    sweep releases them at their expires_at, so funds are never encumbered
    forever without an operator action.
    """
    import asyncio

    from app.db.base import scoped_session
    from app.wallet.service import expire_stale_holds

    async def run():
        async with scoped_session() as session:
            count = await expire_stale_holds(session)
            await session.commit()
            return count

    try:
        count = asyncio.run(run())
        logger.info("Expired %d stale holds", count)
        return count
    except Exception:
        logger.exception("Stale-hold expiry failed")
        raise
