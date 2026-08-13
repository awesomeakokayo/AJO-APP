"""Cycle advancement and circle completion tests (incl. trust facts)."""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select

from app.circles.constants import (
    CIRCLE_STATUS_ACTIVE,
    CIRCLE_STATUS_COMPLETED,
    MEMBERSHIP_COMPLETED,
)
from app.contributions import repository
from app.contributions.constants import (
    CYCLE_ACTIVE,
    CYCLE_COMPLETED,
    PAYOUT_COMPLETED,
    PAYOUT_ELIGIBLE,
)
from app.contributions.lifecycle import finalize_cycle_and_advance
from app.contributions.payout import complete_payout, initiate_payout
from app.users.models import TrustEvent
from app.wallet.balances import wallet_balance
from app.wallet.repository import get_default_wallet
from app.wallet.service import credit_wallet
from app.contributions.tests.conftest import make_plan, make_user, pay_all_cycle

AMOUNT = Decimal("200.00")
AMOUNT_MINOR = 20000


async def _fund_all(db, memberships, cycles):
    # Every member funds their contribution for every cycle into their own wallet.
    per_member = len(cycles) * AMOUNT_MINOR
    for m in memberships:
        await credit_wallet(
            db,
            user_id=m.user_id,
            amount_kobo=per_member,
            currency="NGN",
            idempotency_key=f"lifecycle-fund-{m.id}",
        )


async def test_cycle_advances_after_payout_and_circle_completes(db):
    users = [await make_user(db, f"G{i}") for i in range(3)]
    circle, memberships = await make_plan(db, users, amount=AMOUNT)
    cycles = await repository.list_cycles(db, circle.id)
    assert [c.status for c in cycles] == [CYCLE_ACTIVE, "scheduled", "scheduled"]

    for cycle in cycles:
        await pay_all_cycle(db, cycle, memberships)
        await db.flush()

    await _fund_all(db, memberships, cycles)

    for cycle in cycles:
        payout = await repository.get_payout_of_cycle(db, cycle.id)
        assert payout.status in (PAYOUT_ELIGIBLE, PAYOUT_COMPLETED)
        if payout.status != PAYOUT_ELIGIBLE:
            continue
        await initiate_payout(db, payout_id=payout.id)
        await complete_payout(db, payout_id=payout.id)
        result = await finalize_cycle_and_advance(db, payout=payout)
        await db.flush()
        assert result is not None

    await db.commit()

    # All cycles completed; circle completed; memberships finalized.
    cycles = await repository.list_cycles(db, circle.id)
    assert all(c.status == CYCLE_COMPLETED for c in cycles)
    from app.circles import repository as circles_repository

    circle = await circles_repository.get_circle(db, circle.id)
    assert circle.status == CIRCLE_STATUS_COMPLETED
    assert circle.completed_at is not None

    finalized = await circles_repository.get_contributing_memberships(db, circle.id)
    assert all(m.status == MEMBERSHIP_COMPLETED for m in finalized)

    # Recipient counters: each member received exactly one payout.
    for m in memberships:
        assert m.payout_received_count == 1

    # Money is fully redistributed: each member ends with exactly their own
    # contributions (nothing invented, nothing lost).
    for m in memberships:
        wallet = await get_default_wallet(db, m.user_id, "NGN")
        assert (await wallet_balance(db, wallet.id)).ledger_balance == 3 * AMOUNT_MINOR

    # circle.completed trust facts recorded for every member.
    for member in memberships:
        rows = (
            await db.execute(
                select(TrustEvent).where(
                    TrustEvent.user_id == member.user_id,
                    TrustEvent.event_type == "circle.completed",
                )
            )
        ).scalars()
        assert len(list(rows)) == 1


async def test_blocked_payout_halts_circle_progression(db):
    users = [await make_user(db, f"H{i}") for i in range(3)]
    circle, memberships = await make_plan(db, users, amount=AMOUNT)
    cycles = await repository.list_cycles(db, circle.id)
    cycle1 = cycles[0]

    # Two members pay; the third misses -> payout blocked, no advancement.
    await pay_all_cycle(db, cycle1, memberships[:2])
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    missed = next(o for o in obligations if o.membership_id == memberships[2].id)
    missed.status = "missed"
    missed.missed_at = datetime.now(timezone.utc)
    await db.flush()

    from app.contributions.payout import evaluate_payout_eligibility

    await evaluate_payout_eligibility(db, cycle=cycle1)
    await db.flush()
    payout = await repository.get_payout_of_cycle(db, cycle1.id)
    assert payout.status == "blocked"

    from app.circles import repository as circles_repository

    circle = await circles_repository.get_circle(db, circle.id)
    assert circle.status == CIRCLE_STATUS_ACTIVE
    assert payout.completed_at is None
    await db.commit()
