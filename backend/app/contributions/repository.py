from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.contributions.models import (
    ContributionAudit,
    ContributionCycle,
    ContributionObligation,
    ContributionPenalty,
    ContributionPlan,
    PayoutFundingAllocation,
    PayoutObligation,
)


async def get_plan(session, circle_id: UUID):
    return (
        await session.execute(
            select(ContributionPlan).where(ContributionPlan.circle_id == circle_id)
        )
    ).scalar_one_or_none()


async def get_obligation(session, obligation_id: UUID):
    return (
        await session.execute(
            select(ContributionObligation).where(ContributionObligation.id == obligation_id)
        )
    ).scalar_one_or_none()


async def get_obligation_by_intent(session, intent_id: UUID):
    return (
        await session.execute(
            select(ContributionObligation).where(
                ContributionObligation.payment_intent_id == intent_id
            )
        )
    ).scalar_one_or_none()


async def list_circle_obligations(session, circle_id: UUID):
    return list(
        (
            await session.execute(
                select(ContributionObligation)
                .where(ContributionObligation.circle_id == circle_id)
                .order_by(ContributionObligation.due_at)
            )
        ).scalars()
    )


async def list_user_obligations(session, user_id: UUID):
    from app.circles.models import CircleMembership

    return list(
        (
            await session.execute(
                select(ContributionObligation)
                .join(CircleMembership, CircleMembership.id == ContributionObligation.membership_id)
                .where(CircleMembership.user_id == user_id)
                .order_by(ContributionObligation.due_at)
            )
        ).scalars()
    )


async def list_due_for_transition(session, now: datetime, limit: int):
    return list(
        (
            await session.execute(
                select(ContributionObligation)
                .where(
                    ContributionObligation.status.in_(("scheduled", "due", "grace_period", "late")),
                    ContributionObligation.due_at <= now,
                )
                .order_by(ContributionObligation.due_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).scalars()
    )


async def list_cycles(session, circle_id: UUID):
    return list(
        (
            await session.execute(
                select(ContributionCycle)
                .where(ContributionCycle.circle_id == circle_id)
                .order_by(ContributionCycle.number)
            )
        ).scalars()
    )


async def get_cycle(session, cycle_id: UUID):
    return (
        await session.execute(
            select(ContributionCycle)
            .where(ContributionCycle.id == cycle_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def get_next_cycle(session, cycle: ContributionCycle):
    return (
        await session.execute(
            select(ContributionCycle).where(
                ContributionCycle.circle_id == cycle.circle_id,
                ContributionCycle.number == cycle.number + 1,
            )
        )
    ).scalar_one_or_none()


async def list_cycle_obligations(session, cycle_id: UUID):
    return list(
        (
            await session.execute(
                select(ContributionObligation)
                .where(ContributionObligation.cycle_id == cycle_id)
                .order_by(ContributionObligation.due_at)
            )
        ).scalars()
    )


async def get_cycle_obligation_for_membership(
    session, cycle_id: UUID, membership_id: UUID
):
    return (
        await session.execute(
            select(ContributionObligation).where(
                ContributionObligation.cycle_id == cycle_id,
                ContributionObligation.membership_id == membership_id,
            )
        )
    ).scalar_one_or_none()


async def list_circle_payouts(session, circle_id: UUID):
    return list(
        (
            await session.execute(
                select(PayoutObligation)
                .where(PayoutObligation.circle_id == circle_id)
                .order_by(PayoutObligation.payout_position)
            )
        ).scalars()
    )


async def list_user_payouts(session, user_id: UUID):
    from app.circles.models import CircleMembership

    return list(
        (
            await session.execute(
                select(PayoutObligation)
                .join(CircleMembership, CircleMembership.id == PayoutObligation.membership_id)
                .where(CircleMembership.user_id == user_id)
                .order_by(PayoutObligation.payout_position)
            )
        ).scalars()
    )


async def get_payout(session, payout_id: UUID):
    return (
        await session.execute(select(PayoutObligation).where(PayoutObligation.id == payout_id))
    ).scalar_one_or_none()


async def get_payout_of_cycle(session, cycle_id: UUID):
    return (
        await session.execute(select(PayoutObligation).where(PayoutObligation.cycle_id == cycle_id))
    ).scalar_one_or_none()


async def list_payout_allocations(session, payout_id: UUID, statuses=None):
    stmt = select(PayoutFundingAllocation).where(
        PayoutFundingAllocation.payout_obligation_id == payout_id
    )
    if statuses:
        stmt = stmt.where(PayoutFundingAllocation.status.in_(statuses))
    return list(
        (await session.execute(stmt.order_by(PayoutFundingAllocation.created_at))).scalars()
    )


async def get_funding_allocation(session, payout_id: UUID, obligation_id: UUID):
    return (
        await session.execute(
            select(PayoutFundingAllocation).where(
                PayoutFundingAllocation.payout_obligation_id == payout_id,
                PayoutFundingAllocation.contribution_obligation_id == obligation_id,
            )
        )
    ).scalar_one_or_none()


async def get_penalty(session, penalty_id: UUID):
    return (
        await session.execute(
            select(ContributionPenalty).where(ContributionPenalty.id == penalty_id)
        )
    ).scalar_one_or_none()


async def get_penalty_by_obligation_type(session, obligation_id: UUID, penalty_type: str):
    return (
        await session.execute(
            select(ContributionPenalty).where(
                ContributionPenalty.obligation_id == obligation_id,
                ContributionPenalty.penalty_type == penalty_type,
            )
        )
    ).scalar_one_or_none()


async def list_obligation_penalties(session, obligation_id: UUID):
    return list(
        (
            await session.execute(
                select(ContributionPenalty)
                .where(ContributionPenalty.obligation_id == obligation_id)
                .order_by(ContributionPenalty.applied_at)
            )
        ).scalars()
    )


async def list_circle_penalties(session, circle_id: UUID):
    return list(
        (
            await session.execute(
                select(ContributionPenalty)
                .where(ContributionPenalty.circle_id == circle_id)
                .order_by(ContributionPenalty.applied_at)
            )
        ).scalars()
    )


async def audit(session, circle_id, action: str, *, obligation_id=None, reason=None):
    session.add(
        ContributionAudit(
            circle_id=circle_id, obligation_id=obligation_id, action=action, reason=reason
        )
    )
