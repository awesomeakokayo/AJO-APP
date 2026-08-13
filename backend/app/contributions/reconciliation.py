"""Read-only reconciliation checks for the Contribution Engine.

These invariants are cheap queries over the obligation/plan tables and never
write. They assert the "we never invent money" rule and exact-allocation
matching, plus the ledger-bridge claims of every completed payout.
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contributions import repository
from app.contributions.constants import ALLOCATION_SUCCEEDED, OBLIGATION_PAID, PAYOUT_COMPLETED
from app.contributions.models import ContributionPaymentAllocation


async def _allocated_minor(session: AsyncSession, obligation_id) -> int:
    stmt = select(func.coalesce(func.sum(ContributionPaymentAllocation.amount_minor), 0)).where(
        ContributionPaymentAllocation.obligation_id == obligation_id
    )
    return int((await session.execute(stmt)).scalar_one())


async def reconcile_paid_obligations(session: AsyncSession, circle_id) -> list[str]:
    """Exact-match: every PAID obligation has an allocation for exactly its amount."""
    violations: list[str] = []
    paid = await repository.list_circle_obligations(session, circle_id)
    paid = [o for o in paid if o.status == OBLIGATION_PAID]
    for obligation in paid:
        allocated = await _allocated_minor(session, obligation.id)
        if allocated != obligation.amount_minor:
            violations.append(
                f"obligation {obligation.id} paid {obligation.amount_minor} but allocated {allocated}"
            )
        if obligation.payment_intent_id is None:
            violations.append(f"obligation {obligation.id} paid without a payment intent")
    return violations


async def reconcile_payout_transfers(session: AsyncSession, circle_id) -> list[str]:
    """Full transfer identity for completed payouts: allocations sum matches net."""
    violations: list[str] = []
    plan = await repository.get_plan(session, circle_id)
    if plan is None:
        return violations
    for payout in await repository.list_circle_payouts(session, circle_id):
        if payout.status != PAYOUT_COMPLETED:
            continue
        allocations = await repository.list_payout_allocations(session, payout.id)
        if not allocations:
            violations.append(f"payout {payout.id} completed with no funding allocations")
            continue
        transferred = sum(a.transferred_amount_minor for a in allocations)
        if any(a.status != ALLOCATION_SUCCEEDED for a in allocations):
            violations.append(f"payout {payout.id} has unfailed allocations marked completed")
        # Non-recipient obligations transferred; recipient keeps their own.
        if transferred != payout.net_amount_minor - plan.amount_minor:
            violations.append(
                f"payout {payout.id} transferred {transferred} but expected {payout.net_amount_minor - plan.amount_minor}"
            )
        for a in allocations:
            if a.expected_amount_minor != plan.amount_minor:
                violations.append(f"allocation {a.id} expected amount diverged from plan")
    return violations


async def reconcile_penalties(session: AsyncSession, circle_id) -> list[str]:
    """Penalty immutability surfaces, untouched by waivers."""
    violations: list[str] = []
    for penalty in await repository.list_circle_penalties(session, circle_id):
        if penalty.remaining_amount_minor != penalty.amount_minor - penalty.waived_amount_minor:
            violations.append(
                f"penalty {penalty.id} remaining/waived sum diverges from original amount"
            )
        if penalty.remaining_amount_minor < 0 or penalty.waived_amount_minor < 0:
            violations.append(f"penalty {penalty.id} has negative amount fields")
    return violations


async def reconcile_circle(
    session: AsyncSession, circle_id, *, include_payouts: bool = False
) -> dict:
    """Run all read-only checks; returns {'violations': [...]} (empty when clean)."""
    violations: list[str] = []
    violations.extend(await reconcile_paid_obligations(session, circle_id))
    if include_payouts:
        violations.extend(await reconcile_payout_transfers(session, circle_id))
    violations.extend(await reconcile_penalties(session, circle_id))
    return {"violations": violations}
