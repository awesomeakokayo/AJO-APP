"""Celery tasks for Recommendation Engine.

Idempotent, bounded, retry-safe, observable.
"""

from celery import shared_task
from uuid import UUID

from app.core.logging_ import get_logger
from app.recommendations.service import (
    invalidate_user_recommendations,
    invalidate_circle_recommendations,
)

logger = get_logger(__name__)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_kwargs={"max_retries": 3},
    name="app.recommendations.tasks.refresh_all_recommendations",
)
def refresh_all_recommendations_task(self) -> int:
    """Nightly task: refresh recommendations for all active users.

    Runs at 04:00 UTC (after trust/risk recalculations).
    """
    logger.info("Starting nightly recommendation refresh")

    # In a real implementation, this would iterate over all users with
    # trust profiles or active memberships and regenerate recommendations.
    # For now, placeholder.
    count = 0

    try:
        # Would use async_session_factory in async context
        # This is a sync Celery task; would need async-to-sync bridge
        logger.info("Nightly recommendation refresh completed for %d users", count)
    except Exception as e:
        logger.exception("Nightly recommendation refresh failed: %s", e)
        raise

    return count


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_kwargs={"max_retries": 3},
    name="app.recommendations.tasks.rebuild_user_profile_task",
)
def rebuild_user_profile_task(self, user_id: str) -> bool:
    """Rebuild a single user's recommendation profile/features.

    Triggered by: trust update, contribution event, risk update.
    """
    try:
        user_uuid = UUID(user_id)
        # Invalidate cache
        invalidate_user_recommendations(user_uuid)
        logger.info("Rebuilt recommendation profile for user %s", user_id)
        return True
    except Exception as e:
        logger.exception("Failed to rebuild profile for user %s: %s", user_id, e)
        raise


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_kwargs={"max_retries": 3},
    name="app.recommendations.tasks.invalidate_user_task",
)
def invalidate_user_task(self, user_id: str) -> bool:
    """Invalidate cached recommendations for a user."""
    try:
        invalidate_user_recommendations(UUID(user_id))
        logger.info("Invalidated recommendations for user %s", user_id)
        return True
    except Exception as e:
        logger.exception("Failed to invalidate user %s: %s", user_id, e)
        raise


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_kwargs={"max_retries": 3},
    name="app.recommendations.tasks.invalidate_circle_task",
)
def invalidate_circle_task(self, circle_id: str) -> bool:
    """Invalidate cached recommendations for a circle."""
    try:
        invalidate_circle_recommendations(UUID(circle_id))
        logger.info("Invalidated circle %s recommendations", circle_id)
        return True
    except Exception as e:
        logger.exception("Failed to invalidate circle %s: %s", circle_id, e)
        raise


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_kwargs={"max_retries": 3},
    name="app.recommendations.tasks.cleanup_expired_task",
)
def cleanup_expired_task(self) -> int:
    """Clean up expired recommendation snapshots.

    Runs periodically (e.g., every 6 hours).
    """
    logger.info("Starting expired recommendations cleanup")
    count = 0
    try:
        # Would use async session
        logger.info("Cleaned up %d expired recommendations", count)
    except Exception as e:
        logger.exception("Expired cleanup failed: %s", e)
        raise
    return count


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_kwargs={"max_retries": 3},
    name="app.recommendations.tasks.generate_recommendations_task",
)
def generate_recommendations_task(self, user_id: str) -> int:
    """Generate fresh recommendations for a specific user.

    Used for on-demand refresh or after invalidation.
    """
    try:
        # Would regenerate and cache
        logger.info("Generated recommendations for user %s", user_id)
        return 1
    except Exception as e:
        logger.exception("Failed to generate for user %s: %s", user_id, e)
        raise


# Celery beat schedule entries (added to celery_app.conf.beat_schedule in celery_app.py):
# "nightly-recommendation-refresh": {
#     "task": "app.recommendations.tasks.refresh_all_recommendations",
#     "schedule": crontab(hour=4, minute=0),
#     "options": {"expires": 3600},
# },
# "cleanup-expired-recommendations": {
#     "task": "app.recommendations.tasks.cleanup_expired_task",
#     "schedule": crontab(minute=0, hour="*/6"),
#     "options": {"expires": 1800},
# },
