"""Cycle advancement and circle completion when contributions conclude.

After a payout for a cycle completes, the cycle closes and the next scheduled
cycle becomes active. When the final cycle concludes, the circle itself is
completed (system-actored) and every contributing member receives a
circle.completed trust fact from the Contribution Engine (facts only, never a
score).
"""

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.circles import repository as circles_repository
from app.circles.service import complete_circle_automatically
from app.contributions import events, repository
from app.contributions.constants import CYCLE_ACTIVE, CYCLE_COMPLETED, CYCLE_TRANSITIONS
from app.contributions.exceptions import ContributionInvalidState
from app.contributions.payout import evaluate_payout_eligibility
from app.core.logging_ import get_logger
from app.trust.publish import record_and_enqueue

logger = get_logger(__name__)


def _transition(obj, transitions, target: str):
    if target not in transitions.get(obj.status, set()):
        raise ContributionInvalidState(f"Cannot transition from {obj.status} to {target}")
    obj.status = target


async def finalize_cycle_and_advance(
    session: AsyncSession, *, payout, now: datetime | None = None
) -> dict:
    """Close the payout's cycle and either activate the next or complete the circle."""
    now = now or datetime.now(timezone.utc)
    cycle = await repository.get_cycle(session, payout.cycle_id)
    if cycle is None:
        raise ContributionInvalidState("Cycle not found for completed payout")

    _transition(cycle, CYCLE_TRANSITIONS, CYCLE_COMPLETED)
    cycle.completed_at = now
    await repository.audit(
        session, cycle.circle_id, events.EVENT_CYCLE_COMPLETED, reason="payout completed"
    )

    next_cycle = await repository.get_next_cycle(session, cycle)
    if next_cycle is not None:
        _transition(next_cycle, CYCLE_TRANSITIONS, CYCLE_ACTIVE)
        # The next cycle's payout may have become eligible while it was still
        # scheduled (early payments); sync its status now that it is active.
        await evaluate_payout_eligibility(session, cycle=next_cycle)
        await events.publish(
            session,
            events.EVENT_CYCLE_COMPLETED,
            payload={"cycle_id": str(cycle.id), "number": cycle.number},
        )
        await events.publish(
            session,
            events.EVENT_CYCLE_STARTED,
            payload={"cycle_id": str(next_cycle.id), "number": next_cycle.number},
        )
        return {"advanced": True, "next_cycle_id": str(next_cycle.id)}

    circle = await circles_repository.get_circle(session, cycle.circle_id)
    if circle is not None:
        await complete_circle_automatically(session, circle)
        await _emit_circle_completed_facts(session, circle)

    await events.publish(
        session,
        events.EVENT_CYCLE_COMPLETED,
        payload={"cycle_id": str(cycle.id), "number": cycle.number, "final": True},
    )
    return {"advanced": False, "circle_completed": bool(circle)}


async def _emit_circle_completed_facts(session: AsyncSession, circle) -> None:
    """Record one trust fact per contributing member (facts only)."""
    memberships = await circles_repository.get_memberships(session, circle.id)
    for membership in memberships:
        await record_and_enqueue(
            session,
            "circle.completed",
            user_id=membership.user_id,
            source="contributions",
            reason="contribution cycle completion",
            related_entity_ref=f"circle:{circle.id}",
            metadata={"circle_id": str(circle.id), "membership_id": str(membership.id)},
        )
