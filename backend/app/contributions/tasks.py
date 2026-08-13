"""Time-based contribution jobs: deadline advancement and payout execution."""

from app.core.celery_app import celery_app


@celery_app.task
def advance_contribution_deadlines_task(limit: int = 200) -> int:
    import asyncio
    from app.contributions.service import advance_due_states
    from app.db.base import async_session_factory

    async def run():
        async with async_session_factory() as session:
            count = await advance_due_states(session, limit=limit)
            await session.commit()
            return count

    return asyncio.run(run())


@celery_app.task
def advance_payouts_task(limit: int = 50) -> dict:
    """Initiate + complete eligible/in-flight payouts and advance cycles.

    The sweep is resumable: every allocation is idempotent and every wallet
    transfer carries an idempotency key, so partial execution is retried for
    un-succeeded allocations only.
    """
    import asyncio
    from sqlalchemy import select

    from app.contributions.constants import (
        PAYOUT_COMPLETED,
        PAYOUT_ELIGIBLE,
        PAYOUT_FAILED,
        PAYOUT_FUNDING,
        PAYOUT_PARTIALLY_EXECUTED,
        PAYOUT_READY_FOR_COMPLETION,
    )
    from app.contributions.lifecycle import finalize_cycle_and_advance
    from app.contributions.models import PayoutObligation
    from app.contributions.payout import process_payout
    from app.db.base import async_session_factory

    _ACTIONABLE = (
        PAYOUT_ELIGIBLE,
        PAYOUT_FUNDING,
        PAYOUT_PARTIALLY_EXECUTED,
        PAYOUT_READY_FOR_COMPLETION,
        PAYOUT_FAILED,
    )

    async def run():
        processed = {"initiated": 0, "completed": 0, "cycles_advanced": 0}
        async with async_session_factory() as session:
            rows = (
                await session.execute(
                    select(PayoutObligation)
                    .where(PayoutObligation.status.in_(_ACTIONABLE))
                    .order_by(PayoutObligation.eligible_at, PayoutObligation.created_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).scalars()
            payouts = list(rows)
            for payout in payouts:
                processed["initiated"] += 1
                payout = await process_payout(session, payout_id=payout.id, actor_user_id=None)
                await session.flush()
                if payout is not None and payout.status == PAYOUT_COMPLETED:
                    processed["completed"] += 1
                    result = await finalize_cycle_and_advance(session, payout=payout)
                    await session.flush()
                    if result.get("advanced"):
                        processed["cycles_advanced"] += 1
            await session.commit()
            return processed

    return asyncio.run(run())
