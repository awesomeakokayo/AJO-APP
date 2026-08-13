"""Celery tasks for risk reassessment.

Mirrors app.trust.tasks: a per-user task (dispatched by the subscriber in
production) and a nightly full refresh. Runs pure signal collection + scoring
in worker-owned transactions.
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


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30, acks_late=True)
def recalculate_user_risk_task(self, user_id: str, correlation_id: str | None = None) -> float:
    """Re-assess a single user's risk end-to-end."""
    from app.db.base import async_session_factory
    from app.risk.service import refresh_user_risk

    async def _run():
        async with async_session_factory() as session:
            score = await refresh_user_risk(user_id, session)
            return float(score)

    try:
        score = _run_async(_run)
        logger.info("Risk recalculated for user %s -> score %.3f", user_id, score)
        return score
    except Exception as exc:
        logger.exception("Risk recalculation failed for user %s", user_id)
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=1, default_retry_delay=600)
def refresh_all_risk_task(self) -> int:
    """Nightly full pass over every relevant user."""
    from app.risk.service import refresh_all_risk

    try:
        total = _run_async(refresh_all_risk)
        logger.info("Nightly risk refresh completed for %d users", total)
        return total
    except Exception as exc:
        logger.exception("Nightly risk refresh failed")
        raise self.retry(exc=exc)
