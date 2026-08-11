"""Celery tasks for trust recalculation."""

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


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30, acks_late=True)
def recalculate_trust_task(self, user_id: str, correlation_id: str | None = None) -> int:
    from app.db.base import async_session_factory
    from app.trust.service import recalculate_trust

    async def _recalc():
        async with async_session_factory() as session:
            level = await recalculate_trust(user_id, session, trigger_event_id=correlation_id)
            await session.commit()
            return level

    try:
        level = _run_async(_recalc)
        logger.info("Trust recalculated for user %s -> level %d", user_id, level)
        return level
    except Exception as exc:
        logger.exception("Trust recalculation failed for user %s", user_id)
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=1, default_retry_delay=600)
def nightly_recalculate_trust_task(self) -> int:
    """Nightly (02:00 UTC) full pass over every trust profile."""

    from sqlalchemy import select

    from app.db.base import async_session_factory
    from app.trust.service import recalculate_trust
    from app.users.models import TrustProfile

    async def _nightly():
        async with async_session_factory() as session:
            result = await session.execute(
                select(TrustProfile.user_id).order_by(TrustProfile.user_id)
            )
            user_ids = [row[0] for row in result]

        count = 0
        for uid in user_ids:
            try:
                async with async_session_factory() as session:
                    await recalculate_trust(uid, session)
                    await session.commit()
                    count += 1
            except Exception as exc:
                logger.warning("Nightly recalc skipped user %s: %s", uid, exc)
        return count

    try:
        total = _run_async(_nightly)
        logger.info("Nightly trust recalculation completed for %d profiles", total)
        return total
    except Exception as exc:
        logger.exception("Nightly trust recalculation failed")
        raise self.retry(exc=exc)
