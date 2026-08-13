"""Event subscriber wiring for automatic risk reassessment.

register_risk_subscribers() must run once at startup (FastAPI lifespan +
Celery worker). Risk is a pure read/analyze layer: on any organizer- or
security-relevant event it recomputes the affected organizer's risk and
persists a new RiskAssessment snapshot + the mirrored user.risk_score. It never
mutates wallet, payment or circle state.

Trigger set
-----------
Circle lifecycle (organizer is the actor or target):
  circle.created / circle.activated / circle.completed / circle.cancelled
Contribution facts (organizer quality shifts when obligations/payouts move):
  contribution.missed / contribution.paid_late / contribution.paid_on_time /
  contribution.paid_early / contribution.recovered / contribution.penalty_waived /
  contribution.penalty_applied
Payout failure:
  payout.failed
Security posture (affects overall, not organizer quality):
  security.failed_login_threshold
"""

import uuid

from app.core import config
from app.core.logging_ import get_logger
from app.core.redis_client import get_redis
from app.shared.events import DomainEvent, subscribe

logger = get_logger(__name__)

_LOCK_TTL_S = 120
_LOCK_BLOCKING_S = 5


async def _dispatch_risk(event: DomainEvent) -> None:
    """Recompute risk for the organizer referenced by an event."""
    from app.db.base import async_session_factory

    circle_id = (event.payload or {}).get("circle_id")
    correlation_id = event.correlation_id or event.event_id

    if config.settings.app_env in ("staging", "production"):
        try:
            from app.risk.tasks import recalculate_user_risk_task

            # Organizer quality events carry a circle_id; map to organizer.
            # Security events carry a user_id directly.
            user_id = await _resolve_user_id(circle_id, event.user_id)
            if user_id is None:
                return
            recalculate_user_risk_task.apply_async(
                kwargs={"user_id": str(user_id), "correlation_id": correlation_id}
            )
            return
        except Exception:
            logger.warning("Celery dispatch failed; falling back to in-process risk recalc")

    # In-process fallback (development/testing or worker unavailable).
    user_id = await _resolve_user_id(circle_id, event.user_id)
    if user_id is None:
        return
    from app.risk.service import refresh_user_risk

    try:
        async with async_session_factory() as session:
            await refresh_user_risk(user_id, session)
    except Exception:
        logger.exception(
            "In-process risk recalc failed for user %s (event %s)", user_id, event.event_id
        )
        raise


async def _resolve_user_id(circle_id: str | None, fallback_user_id: str | None) -> uuid.UUID | None:
    """Find the organizer to reassess.

    Organizer-quality events carry circle_id -> resolve the circle's organizer.
    Security events carry user_id directly.
    """
    if circle_id:
        from app.circles.repository import get_circle
        from app.db.base import async_session_factory

        async with async_session_factory() as session:
            circle = await get_circle(session, uuid.UUID(circle_id))
            if circle is not None:
                return circle.organizer_id
        return None
    if fallback_user_id:
        return uuid.UUID(fallback_user_id)
    return None


async def _on_organizer_event(event: DomainEvent) -> None:
    if not event.user_id:
        return
    r = await get_redis()
    lock = r.lock(f"risk:lock:{event.user_id}", timeout=_LOCK_TTL_S)
    if not await lock.acquire(blocking_timeout=_LOCK_BLOCKING_S):
        logger.warning(
            "Risk lock busy for user %s; dropping event %s", event.user_id, event.event_id
        )
        return
    try:
        await _dispatch_risk(event)
    finally:
        await lock.release()


async def _on_security_event(event: DomainEvent) -> None:
    # Security events shift the overall score; the actor is the user.
    await _dispatch_risk(event)


def register_risk_subscribers() -> None:
    """Register all risk-relevant event triggers."""
    for base_type in _ORGANIZER_EVENT_TYPES:
        subscribe(f"{base_type}.v1", _on_organizer_event)
    subscribe("security.failed_login_threshold.v1", _on_security_event)


_ORGANIZER_EVENT_TYPES = [
    "circle.created",
    "circle.activated",
    "circle.completed",
    "circle.cancelled",
    "contribution.missed",
    "contribution.paid_late",
    "contribution.paid_on_time",
    "contribution.paid_early",
    "contribution.recovered",
    "contribution.penalty_waived",
    "contribution.penalty_applied",
    "payout.failed",
]
