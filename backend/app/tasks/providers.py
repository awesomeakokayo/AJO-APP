"""
Background Celery tasks for provider interactions.

Tasks that can run asynchronously:
- Sending OTP via Termii/Twilio (non-blocking)
- KYC verification callback polling
- Trust score recalculation
"""

from app.core.celery_app import celery_app
from app.core.logging_ import get_logger

logger = get_logger(__name__)


@celery_app.task(bind=True, max_retries=3, default_retry_delay=30)
def send_otp_task(self, recipient: str, message: str) -> dict:
    """
    Async OTP delivery via Termii (primary) or Twilio (backup).
    Called from the service layer when the request path should not block.
    """
    import asyncio
    from app.auth.providers.otp_provider import send_otp_with_fallback

    try:
        loop = asyncio.new_event_loop()
        result = loop.run_until_complete(send_otp_with_fallback(recipient, message))
        loop.close()
        logger.info("OTP task completed for %s", recipient)
        return result
    except Exception as exc:
        logger.error("OTP task failed for %s: %s", recipient, exc)
        raise self.retry(exc=exc)


@celery_app.task(bind=True, max_retries=2, default_retry_delay=60)
def recalculate_trust_level_task(self, user_id: str) -> int:
    """Recalculate a user's trust score from accumulated TrustEvents."""
    import asyncio
    from sqlalchemy import select
    from app.db.base import async_session_factory
    from app.users.models import TrustProfile, TrustEvent

    async def _recalc():
        async with async_session_factory() as session:
            result = await session.execute(
                select(TrustProfile).where(TrustProfile.user_id == user_id)
            )
            profile = result.scalar_one_or_none()
            if not profile:
                return 0

            events = await session.execute(
                select(TrustEvent).where(TrustEvent.user_id == user_id)
            )
            score = 0.0
            for ev in events.scalars():
                score += ev.weight if ev.direction == "increase" else -ev.weight

            from datetime import datetime, timezone
            score = max(0.0, min(5.0, score))
            profile.overall_trust_index = score

            thresholds = [(4.5, 5), (3.5, 4), (2.5, 3), (1.5, 2), (0.5, 1)]
            new_level = 0
            for threshold, level in thresholds:
                if score >= threshold:
                    new_level = level
                    break

            profile.trust_level = new_level
            profile.last_recalculated_at = datetime.now(timezone.utc)
            await session.flush()
            await session.commit()
            return new_level

    try:
        loop = asyncio.new_event_loop()
        level = loop.run_until_complete(_recalc())
        loop.close()
        logger.info("Trust recalculated for user %s — level %d", user_id, level)
        return level
    except Exception as exc:
        logger.error("Trust recalculation failed for user %s: %s", user_id, exc)
        raise self.retry(exc=exc)
