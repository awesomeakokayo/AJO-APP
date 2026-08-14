"""Full contribution-cycle integration journey.

Drives the entire product loop through the real components — outbox drainer,
event bus, contribution subscriber, payout engine, cycle advancement:

    register → fund (wallet credit) → circle → activate (via outbox) →
    all members pay (payment.succeeded events via outbox) → payout eligible →
    sweep initiates → completes → cycle advances → next cycles → circle completed

This is the automated version of the live journey from
docs/CODE_REVIEW_FINDINGS.md; every money movement is real (Postgres ledger +
holds), exactly as in production.
"""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.circles import events as circle_events
from app.circles.constants import (
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_ROLE_MEMBER,
    MEMBERSHIP_ROLE_ORGANIZER,
    PAYOUT_ORDER_ENTRY,
)
from app.circles.models import Circle, CircleMembership
from app.contributions import repository
from app.contributions.constants import (
    CYCLE_ACTIVE,
    CYCLE_COMPLETED,
    CYCLE_PAYOUT_IN_PROGRESS,
    OBLIGATION_PAID,
    PAYOUT_COMPLETED,
    PAYOUT_ELIGIBLE,
    PAYOUT_SCHEDULED,
)
from app.contributions.models import ContributionCycle, ContributionPlan
from app.contributions.service import create_obligation_payment_intent, run_payout_sweep
from app.contributions.subscriber import register_contribution_subscribers
from app.contributions.tests.conftest import make_user
from app.payments import events as payment_events
from app.shared.events import clear_subscribers
from app.trust.outbox import drain_batch
from app.wallet import repository as wallet_repository
from app.wallet.balances import wallet_balance
from app.wallet.service import credit_wallet


@pytest.fixture(autouse=True)
async def _subscribers(clean_tables):
    register_contribution_subscribers()
    yield
    clear_subscribers()


async def _drain(session) -> int:
    processed = await drain_batch(session)
    await session.commit()
    return processed


async def _make_active_circle(session, users) -> tuple[Circle, list[CircleMembership]]:
    now = datetime.now(timezone.utc)
    circle = Circle(
        name="Journey Circle",
        status="active",
        organizer_id=users[0].id,
        currency="NGN",
        contribution_amount=Decimal("10000.00"),
        frequency="weekly",
        min_members=3,
        max_members=10,
        payout_order=PAYOUT_ORDER_ENTRY,
        rules_version=1,
        started_at=now,
    )
    session.add(circle)
    await session.flush()
    memberships = []
    for i, user in enumerate(users):
        membership = CircleMembership(
            circle_id=circle.id,
            user_id=user.id,
            role=MEMBERSHIP_ROLE_ORGANIZER if i == 0 else MEMBERSHIP_ROLE_MEMBER,
            status=MEMBERSHIP_ACTIVE,
            joined_at=now + timedelta(seconds=i),
        )
        session.add(membership)
        memberships.append(membership)
    await session.flush()
    return circle, memberships


async def _activate_plan_via_outbox(session, circle) -> ContributionPlan:
    """circle.activated.v1 -> outbox drain -> contributions subscriber -> plan."""
    await circle_events.publish_circle_event(
        session,
        circle_events.EVENT_CIRCLE_ACTIVATED,
        user_id=circle.organizer_id,
        actor="system",
        reason="journey activation",
        payload={"circle_id": str(circle.id)},
    )
    await session.commit()
    assert await _drain(session) >= 1
    plan = await repository.get_plan(session, circle.id)
    assert plan is not None
    return plan


async def _pay_obligation_via_events(session, obligation, user_id) -> None:
    """Pay a contribution exactly like the HTTP flow: intent -> wallet credit
    (the payments bridge) -> payment.succeeded.v1 outbox event."""
    intent, _ = await create_obligation_payment_intent(
        session, obligation_id=obligation.id, user_id=user_id
    )
    await credit_wallet(
        session,
        user_id=user_id,
        amount_kobo=obligation.amount_minor,
        currency=obligation.currency,
        reference_type="payment_intent",
        reference_id=intent.id,
        description="Journey wallet funding",
        correlation_id=str(uuid.uuid4()),
        idempotency_key=f"payment:{intent.id}:fund",
        created_by=user_id,
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_SUCCEEDED,
        user_id=user_id,
        source="payments",
        reason="payment succeeded",
        payload=payment_events.payment_payload(
            payment_id=uuid.uuid4(),
            payment_intent_id=intent.id,
            user_id=user_id,
            amount_minor=obligation.amount_minor,
            currency=obligation.currency,
            status="succeeded",
        ),
    )


async def _owner_of(session, obligation) -> uuid.UUID:
    membership = await session.get(CircleMembership, obligation.membership_id)
    assert membership is not None
    return membership.user_id


async def _pay_cycle(session, cycle) -> None:
    obligations = await repository.list_cycle_obligations(session, cycle.id)
    assert len(obligations) == 3
    for obligation in obligations:
        await _pay_obligation_via_events(session, obligation, await _owner_of(session, obligation))
    await session.commit()
    assert await _drain(session) >= 3


async def test_full_cycle_journey(db):
    # ---- register -----------------------------------------------------------
    users = [await make_user(db, f"Member{i}") for i in range(3)]

    # ---- circle -> activate (via outbox) -> plan materialized ---------------
    circle, memberships = await _make_active_circle(db, users)
    plan = await _activate_plan_via_outbox(db, circle)
    assert plan.cycle_count == 3

    cycles = list(
        (
            await db.execute(
                select(ContributionCycle)
                .where(ContributionCycle.plan_id == plan.id)
                .order_by(ContributionCycle.number)
            )
        ).scalars()
    )
    assert len(cycles) == 3
    cycle1, cycle2, cycle3 = cycles
    assert cycle1.status == CYCLE_ACTIVE
    assert cycle2.status != CYCLE_ACTIVE

    payout1 = await repository.get_payout_of_cycle(db, cycle1.id)
    assert payout1 is not None
    assert payout1.status == PAYOUT_SCHEDULED

    # ---- all members pay cycle 1 (through the outbox) -----------------------
    await _pay_cycle(db, cycle1)

    for obligation in await repository.list_cycle_obligations(db, cycle1.id):
        await db.refresh(obligation)
        assert obligation.status == OBLIGATION_PAID

    await db.refresh(payout1)
    assert payout1.status == PAYOUT_ELIGIBLE
    await db.refresh(cycle1)
    assert cycle1.status == CYCLE_PAYOUT_IN_PROGRESS

    # Funds are encumbered: every member has an active hold.
    for membership in memberships:
        obligations = await repository.list_user_obligations(db, membership.user_id)
        paid = next(o for o in obligations if o.cycle_id == cycle1.id)
        hold = await wallet_repository.get_hold_by_reference(db, "contribution_obligation", paid.id)
        assert hold is not None and hold.status == "active"

    # ---- sweep: initiate -> complete -> cycle advances ----------------------
    sweep = await run_payout_sweep(db, limit=10)
    await db.commit()
    assert sweep["initiated"] >= 1
    assert sweep["completed"] >= 1

    await db.refresh(payout1)
    assert payout1.status == PAYOUT_COMPLETED
    assert payout1.completed_at is not None

    # Recipient (memberships[0]) received the other two members' contributions;
    # their own contribution stays and its hold is released.
    recipient_wallet = await wallet_repository.get_default_wallet(db, users[0].id, "NGN")
    recipient_balance = await wallet_balance(db, recipient_wallet.id)
    assert recipient_balance.ledger_balance == 3_000_000  # own 1M + 2 captured 1M
    assert recipient_balance.held == 0

    contributor_wallet = await wallet_repository.get_default_wallet(db, users[1].id, "NGN")
    contributor_balance = await wallet_balance(db, contributor_wallet.id)
    # Paid 1M in, then the payout captured it out to the recipient: zeroed,
    # with no residual encumbrance.
    assert contributor_balance.ledger_balance == 0
    assert contributor_balance.held == 0

    # Cycle 1 closed; cycle 2 activated with its own scheduled payout.
    await db.refresh(cycle1)
    await db.refresh(cycle2)
    assert cycle1.status == CYCLE_COMPLETED
    assert cycle2.status == CYCLE_ACTIVE
    payout2 = await repository.get_payout_of_cycle(db, cycle2.id)
    assert payout2 is not None
    assert payout2.status in (PAYOUT_SCHEDULED, PAYOUT_ELIGIBLE)

    # ---- cycle 2 completes, cycle 3 activates ------------------------------
    await _pay_cycle(db, cycle2)
    sweep2 = await run_payout_sweep(db, limit=10)
    await db.commit()
    assert sweep2["completed"] >= 1
    await db.refresh(cycle2)
    await db.refresh(cycle3)
    assert cycle2.status == CYCLE_COMPLETED
    assert cycle3.status == CYCLE_ACTIVE

    # ---- final cycle completes -> the circle completes ----------------------
    await _pay_cycle(db, cycle3)
    sweep3 = await run_payout_sweep(db, limit=10)
    await db.commit()
    assert sweep3["completed"] >= 1

    await db.refresh(cycle3)
    assert cycle3.status == CYCLE_COMPLETED
    circle = await db.get(Circle, circle.id)
    assert circle.status == "completed"
