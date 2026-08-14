"""Time-based contribution jobs: deadline advancement, payout execution, and
self-healing reconciliation of paid-but-unrecorded contributions."""

from app.core.celery_app import celery_app
from app.core.logging_ import get_logger

logger = get_logger(__name__)


@celery_app.task
def advance_contribution_deadlines_task(limit: int = 200) -> int:
    import asyncio
    from app.contributions.service import advance_due_states
    from app.db.base import scoped_session

    async def run():
        async with scoped_session() as session:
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
    from app.contributions.service import run_payout_sweep
    from app.db.base import scoped_session

    async def run():
        async with scoped_session() as session:
            result = await run_payout_sweep(session, limit=limit)
            await session.commit()
            return result

    return asyncio.run(run())


@celery_app.task
def reconcile_paid_contributions_task(limit: int = 100) -> dict:
    """Re-apply succeeded contribution intents whose obligations are unpaid.

    Self-healing for the \"paid but not recorded\" window: the provider
    confirmed and the wallet was credited, but the obligation never reached
    PAID (e.g. the subscriber crashed after the credit, or the funds were
    spent before the hold could be created). Runs hourly via beat.
    """
    import asyncio
    from app.contributions.service import reconcile_paid_contributions

    try:
        result = asyncio.run(reconcile_paid_contributions(limit=limit))
        logger.info("Contribution reconciliation: %s", result)
        return result
    except Exception:
        logger.exception("Contribution reconciliation sweep failed")
        raise
