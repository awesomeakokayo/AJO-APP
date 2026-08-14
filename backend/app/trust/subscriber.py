"""Event subscriber wiring for automatic trust recalculation.

register_trust_subscribers() must run once at startup (FastAPI lifespan and
Celery worker with import_modules). For every trust-affecting event the
subscriber:
  1. acquires a per-user Redis lock (serializes concurrent recalcs),
  2. dispatches Celery-first in managed environments (reliable, worker-owned),
     or runs the recalculation in-process in development/testing,
  3. releases the lock.

Banned users are terminal: recalculation is skipped entirely.
"""

from app.core import config
from app.core.logging_ import get_logger
from app.core.redis_client import get_redis
from app.shared.events import DomainEvent, subscribe
from app.trust.events import is_trust_affecting

logger = get_logger(__name__)

_LOCK_TTL_S = 120
_LOCK_BLOCKING_S = 5


async def _dispatch_recalc(event: DomainEvent) -> None:
    user_id = event.user_id
    if not user_id:
        return

    correlation_id = event.correlation_id or event.event_id

    if config.settings.app_env in ("staging", "production"):
        # Celery-first: recalc in the worker, decoupling request latency.
        try:
            from app.trust.tasks import recalculate_trust_task

            recalculate_trust_task.apply_async(
                kwargs={"user_id": str(user_id), "correlation_id": correlation_id}
            )
            return
        except Exception:
            logger.warning("Celery dispatch failed; falling back to in-process recalc")

    # In-process fallback (development/testing or worker unavailable).
    from app.db.base import async_session_factory
    from app.trust.service import recalculate_trust

    try:
        async with async_session_factory() as session:
            await recalculate_trust(user_id, session, trigger_event_id=correlation_id)
            await session.commit()
    except Exception:
        logger.exception(
            "In-process trust recalc failed for user %s (event %s)",
            user_id,
            event.event_id,
        )
        raise


async def _on_trust_event(event: DomainEvent) -> None:
    if event.user_id is None:
        return
    if not is_trust_affecting(event.base_type):
        return

    r = await get_redis()
    lock = r.lock(f"trust:lock:{event.user_id}", timeout=_LOCK_TTL_S)
    if not await lock.acquire(blocking_timeout=_LOCK_BLOCKING_S):
        logger.warning(
            "Trust recalc lock busy for user %s; dropping event %s", event.user_id, event.event_id
        )
        return
    try:
        await _dispatch_recalc(event)
    finally:
        await lock.release()


def register_trust_subscribers() -> None:
    for event_type in _TRUST_EVENT_TYPES_TO_SUBSCRIBE:
        subscribe(event_type, _on_trust_event)


_TRUST_EVENT_TYPES_TO_SUBSCRIBE = [
    "identity.phone_verified.v1",
    "identity.email_verified.v1",
    "identity.nin_verified.v1",
    "identity.bvn_verified.v1",
    "identity.bank_verified.v1",
    "identity.face_verified.v1",
    "identity.document_verified.v1",
    "security.pin_reset.v1",
    "security.failed_login_threshold.v1",
    "admin.user_suspended.v1",
    "admin.user_reinstated.v1",
    "admin.trust_override.v1",
    # Phase 5 contribution facts (registry-driven; weights in trust.weights).
    "contribution.paid_early.v1",
    "contribution.paid_on_time.v1",
    "contribution.paid_late.v1",
    "contribution.missed.v1",
    "contribution.recovered.v1",
    "circle.completed.v1",
]
