"""Inbound event subscribers for Circle activation and verified payment success."""

import uuid

from app.core.logging_ import get_logger
from app.db.base import async_session_factory
from app.shared.events import subscribe

logger = get_logger(__name__)


async def _circle_activated(event):
    from app.circles.repository import get_circle
    from app.contributions.service import activate_contribution_plan

    circle_id = (event.payload or {}).get("circle_id")
    if not circle_id:
        return
    async with async_session_factory() as session:
        circle = await get_circle(session, uuid.UUID(circle_id))
        if circle:
            await activate_contribution_plan(session, circle)
            await session.commit()


async def _payment_succeeded(event):
    from app.contributions.service import apply_succeeded_payment

    payload = event.payload or {}
    if not payload.get("payment_intent_id") or payload.get("amount") is None:
        return
    async with async_session_factory() as session:
        try:
            await apply_succeeded_payment(
                session,
                event_id=event.event_id,
                payment_intent_id=uuid.UUID(payload["payment_intent_id"]),
                amount_minor=int(payload["amount"]),
                currency=payload.get("currency") or "NGN",
            )
            await session.commit()
        except Exception:
            # Roll back this session, then RE-RAISE: the outbox drainer records
            # the failure (attempts/last_error) and retries the event instead
            # of marking it processed and losing it.
            await session.rollback()
            logger.exception(
                "Contribution payment event failed; will be retried by the outbox",
                extra={"event_id": event.event_id},
            )
            raise


def register_contribution_subscribers():
    subscribe("circle.activated.v1", _circle_activated)
    subscribe("payment.succeeded.v1", _payment_succeeded)
