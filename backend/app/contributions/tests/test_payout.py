"""Payout engine tests: eligibility, wallet transfers, no self-transfer,
partial failure, retry, completion, reconciliation."""

from datetime import datetime, timezone
from decimal import Decimal

from app.circles.models import CircleMembership
from app.contributions import reconciliation, repository
from app.contributions.constants import (
    ALLOCATION_FAILED,
    ALLOCATION_PENDING,
    ALLOCATION_SUCCEEDED,
    PAYOUT_BLOCKED,
    PAYOUT_COMPLETED,
    PAYOUT_ELIGIBLE,
    PAYOUT_PARTIALLY_EXECUTED,
    PAYOUT_READY_FOR_COMPLETION,
)
from app.contributions.payout import (
    complete_payout,
    initiate_payout,
    process_payout,
    evaluate_payout_eligibility,
)
from app.wallet.repository import get_default_wallet
from app.wallet.service import restore_wallet, suspend_wallet
from app.wallet.balances import wallet_balance
from app.contributions.tests.conftest import make_plan, make_user, pay_all_cycle


AMOUNT = Decimal("200.00")
AMOUNT_MINOR = 20000


async def _cycle1_payout(db, circle, cycle):
    return await repository.get_payout_of_cycle(db, cycle.id)


async def test_full_funding_enables_payout_and_transfers(db):
    users = [await make_user(db, f"P{i}") for i in range(3)]
    circle, memberships = await make_plan(db, users, amount=AMOUNT)
    cycles = await repository.list_cycles(db, circle.id)
    cycle1 = cycles[0]

    await pay_all_cycle(db, cycle1, memberships)
    await db.commit()

    payout = await _cycle1_payout(db, circle, cycle1)
    await db.flush()
    assert payout.status == PAYOUT_ELIGIBLE
    assert payout.eligible_at is not None

    allocations = await repository.list_payout_allocations(db, payout.id)
    assert len(allocations) == 2  # three members minus the recipient
    assert all(a.status == ALLOCATION_PENDING for a in allocations)
    assert all(a.expected_amount_minor == AMOUNT_MINOR for a in allocations)
    recipients = {a.recipient_membership_id for a in allocations}
    assert recipients == {payout.membership_id}
    assert all(a.contributor_membership_id != payout.membership_id for a in allocations)

    initiated = await initiate_payout(db, payout_id=payout.id)
    assert initiated == PAYOUT_READY_FOR_COMPLETION
    await complete_payout(db, payout_id=payout.id)
    await db.commit()

    payout = await _cycle1_payout(db, circle, cycle1)
    assert payout.status == PAYOUT_COMPLETED
    assert payout.completed_at is not None

    allocations = await repository.list_payout_allocations(db, payout.id)
    assert all(a.status == ALLOCATION_SUCCEEDED for a in allocations)
    assert all(a.wallet_transaction_id is not None for a in allocations)
    assert sum(a.transferred_amount_minor for a in allocations) == 2 * AMOUNT_MINOR

    # Recipient's own contribution stays; transfers land on top.
    recipient_wallet = await get_default_wallet(db, users[0].id, "NGN")
    bal = await wallet_balance(db, recipient_wallet.id)
    assert bal.ledger_balance == 3 * AMOUNT_MINOR

    contributors = [users[i] for i in (1, 2)]
    for user in contributors:
        w = await get_default_wallet(db, user.id, "NGN")
        assert (await wallet_balance(db, w.id)).ledger_balance == 0

    assert await reconciliation.reconcile_circle(db, circle.id, include_payouts=True) == {
        "violations": []
    }


async def test_blocked_when_funding_can_never_be_complete(db):
    users = [await make_user(db, f"B{i}") for i in range(3)]
    circle, memberships = await make_plan(db, users, amount=AMOUNT)
    cycles = await repository.list_cycles(db, circle.id)
    cycle1 = cycles[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)

    # Only two members pay; the third obligation is force-missed.
    await pay_all_cycle(db, cycle1, memberships[:2])
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    missed_obligation = next(o for o in obligations if o.membership_id == memberships[2].id)
    missed_obligation.status = "missed"
    missed_obligation.missed_at = datetime.now(timezone.utc)
    await db.flush()

    await evaluate_payout_eligibility(db, cycle=cycle1)
    await db.flush()
    payout = await _cycle1_payout(db, circle, cycle1)
    assert payout.status == PAYOUT_BLOCKED
    allocations = await repository.list_payout_allocations(db, payout.id)
    assert allocations == []
    await db.commit()


async def _member_user(db, membership_id):
    member = await db.get(CircleMembership, membership_id)
    return member.user_id


async def test_partial_failure_then_retry_converges(db):
    users = [await make_user(db, f"R{i}") for i in range(3)]
    circle, memberships = await make_plan(db, users, amount=AMOUNT)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    await pay_all_cycle(db, cycle1, memberships)
    await db.commit()

    payout = await _cycle1_payout(db, circle, cycle1)
    allocations = await repository.list_payout_allocations(db, payout.id)
    assert len(allocations) == 2

    # Suspend one contributor's wallet so its hold capture fails while the
    # other contributor's capture succeeds (partial execution).
    suspended_membership = next(
        a for a in allocations if a.contributor_membership_id != memberships[0].id
    ).contributor_membership_id
    suspended_user_id = await _member_user(db, suspended_membership)
    suspended_wallet = await get_default_wallet(db, suspended_user_id, "NGN")
    await suspend_wallet(
        db, suspended_wallet.id, actor_user_id=users[0].id, reason="test suspension"
    )
    await db.flush()

    status = await initiate_payout(db, payout_id=payout.id)
    assert status == PAYOUT_PARTIALLY_EXECUTED
    await db.commit()

    allocations = await repository.list_payout_allocations(db, payout.id)
    statuses = {a.status for a in allocations}
    assert ALLOCATION_SUCCEEDED in statuses
    assert ALLOCATION_FAILED in statuses

    # Restore the wallet and retry: converges to completion.
    await restore_wallet(
        db, suspended_wallet.id, actor_user_id=users[0].id, reason="test restore"
    )
    await db.flush()
    await process_payout(db, payout_id=payout.id)
    await db.commit()

    payout = await _cycle1_payout(db, circle, cycle1)
    assert payout.status == PAYOUT_COMPLETED
    allocations = await repository.list_payout_allocations(db, payout.id)
    assert all(a.status == ALLOCATION_SUCCEEDED for a in allocations)
    assert await reconciliation.reconcile_circle(db, circle.id, include_payouts=True) == {
        "violations": []
    }
    await db.commit()
