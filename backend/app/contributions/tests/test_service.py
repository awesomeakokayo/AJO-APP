"""Service-level tests: activation, payment classification, replay, mismatch."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.contributions import repository
from app.contributions.exceptions import ContributionPaymentMismatch
from app.contributions.models import ContributionPaymentAllocation
from app.contributions.service import activate_contribution_plan, apply_succeeded_payment
from app.users.models import TrustEvent
from app.contributions.tests.conftest import make_plan, make_user, pay_obligation


async def test_activation_is_deterministic_and_idempotent(db):
    users = []
    for i in range(3):
        users.append(await make_user(db, f"A{i}"))
    circle, memberships = await make_plan(db, users, amount=Decimal("500.00"))
    plan1 = await repository.get_plan(db, circle.id)

    again = await activate_contribution_plan(db, circle)
    assert again.id == plan1.id

    plan = await repository.get_plan(db, circle.id)
    assert plan is not None
    assert plan.cycle_count == 3
    assert plan.amount_minor == 50000

    cycles = await repository.list_cycles(db, circle.id)
    assert len(cycles) == 3
    assert cycles[0].status == "active"
    assert cycles[1].status == "scheduled"

    obligations = await repository.list_circle_obligations(db, circle.id)
    assert len(obligations) == 3 * 3  # members x cycles

    payouts = await repository.list_circle_payouts(db, circle.id)
    assert len(payouts) == 3
    assert payouts[0].gross_amount_minor == 150000  # 3 x 50000
    assert payouts[0].net_amount_minor == 150000
    await db.commit()


async def test_month_end_cycle_starts_are_month_end_safe(db):
    users = [await make_user(db, f"M{i}") for i in range(2)]
    started_at = datetime(2024, 1, 31, 10, 0, tzinfo=timezone.utc)  # Jan 31 (leap 2024)
    circle, _ = await make_plan(db, users, frequency="monthly", started_at=started_at)

    cycles = await repository.list_cycles(db, circle.id)
    assert len(cycles) == 2
    feb = datetime(2024, 2, 29, 10, 0, tzinfo=timezone.utc)
    assert cycles[0].starts_at.date() == started_at.date()
    assert cycles[1].starts_at.date() == feb.date()
    await db.commit()


async def test_payment_classification_early(db):
    users = [await make_user(db, f"C{i}") for i in range(2)]
    future = datetime.now(timezone.utc) + timedelta(days=2)
    circle, memberships = await make_plan(db, users, started_at=future)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    await pay_obligation(db, obligation, memberships[0].user_id)
    await db.commit()

    rows = (
        await db.execute(select(TrustEvent).where(TrustEvent.user_id == memberships[0].user_id))
    ).scalars()
    facts = {r.event_type for r in rows}
    assert "contribution.paid_early" in facts


async def test_payment_classification_late_and_recovered(db):
    users = [await make_user(db, f"D{i}") for i in range(2)]
    started_at = datetime.now(timezone.utc) - timedelta(days=2)
    circle, memberships = await make_plan(db, users, frequency="weekly", started_at=started_at)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)

    member = memberships[0]
    obligation = next(o for o in obligations if o.membership_id == member.id)
    await pay_obligation(db, obligation, member.user_id)
    await db.commit()

    rows = (
        await db.execute(select(TrustEvent).where(TrustEvent.user_id == member.user_id))
    ).scalars()
    facts = {r.event_type for r in rows}
    assert "contribution.paid_late" in facts

    # Recovered: then run the deadline machine to miss, then repay.
    other = memberships[1]
    other_obligation = next(o for o in obligations if o.membership_id == other.id)
    o = await repository.get_obligation(db, other_obligation.id)
    o.missed_at = datetime.now(timezone.utc)
    o.status = "missed"
    await db.flush()

    await pay_obligation(db, o, other.user_id)
    await db.commit()
    recovered_facts = {
        r.event_type
        for r in (
            await db.execute(select(TrustEvent).where(TrustEvent.user_id == other.user_id))
        ).scalars()
    }
    assert "contribution.recovered" in recovered_facts
    o = await repository.get_obligation(db, other_obligation.id)
    assert o.recovered_at is not None
    assert o.status == "paid"


async def test_exact_match_prevents_mismatch_payment(db):
    users = [await make_user(db, f"E{i}") for i in range(2)]
    circle, memberships = await make_plan(db, users, amount=Decimal("500.00"))
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    from app.contributions.service import create_obligation_payment_intent

    intent, _ = await create_obligation_payment_intent(
        db, obligation_id=obligation.id, user_id=memberships[0].user_id
    )
    await db.flush()
    with pytest.raises(ContributionPaymentMismatch):
        await apply_succeeded_payment(
            db,
            event_id=str(uuid.uuid4()),
            payment_intent_id=intent.id,
            amount_minor=obligation.amount_minor - 1,
            currency=obligation.currency,
        )


async def test_replay_absorbs_same_event_id(db):
    users = [await make_user(db, f"F{i}") for i in range(2)]
    circle, memberships = await make_plan(db, users, amount=Decimal("500.00"))
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    from app.contributions.service import create_obligation_payment_intent
    from app.wallet.service import credit_wallet

    intent, _ = await create_obligation_payment_intent(
        db, obligation_id=obligation.id, user_id=memberships[0].user_id
    )
    await db.flush()
    event_id = str(uuid.uuid4())
    # Simulate the payments bridge funding the member's wallet before the
    # contribution subscriber consumes the payment.succeeded event.
    await credit_wallet(
        db,
        user_id=memberships[0].user_id,
        amount_kobo=obligation.amount_minor,
        currency=obligation.currency,
        reference_type="payment_intent",
        reference_id=intent.id,
        description="Test wallet funding",
        correlation_id=event_id,
        idempotency_key=f"payment:{intent.id}:fund",
        created_by=memberships[0].user_id,
    )
    await db.flush()
    first = await apply_succeeded_payment(
        db,
        event_id=event_id,
        payment_intent_id=intent.id,
        amount_minor=obligation.amount_minor,
        currency=obligation.currency,
    )
    assert first is not None
    second = await apply_succeeded_payment(
        db,
        event_id=event_id,
        payment_intent_id=intent.id,
        amount_minor=obligation.amount_minor,
        currency=obligation.currency,
    )
    await db.commit()

    assert second is None
    allocations = (
        (
            await db.execute(
                select(ContributionPaymentAllocation).where(
                    ContributionPaymentAllocation.obligation_id == obligation.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(allocations) == 1
