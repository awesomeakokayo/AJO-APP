"""Deadline state machine, penalty application, and waiver immutability."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.contributions import repository
from app.contributions.exceptions import ContributionPenaltyInvalidState
from app.contributions.penalties import waive_penalty
from app.contributions.service import advance_due_states
from app.trust.models import OutboxEvent
from app.users.models import TrustEvent
from app.contributions.tests.conftest import make_plan, make_user


async def test_due_state_dwells_before_grace_and_late(db):
    """A just-due obligation must dwell in `due` (and emit its event) before
    it can be swept into `grace`, then into `late` only once grace lapses."""
    users = [await make_user(db, f"D{i}") for i in range(2)]
    started_at = datetime.now(timezone.utc) - timedelta(days=3)
    circle, memberships = await make_plan(db, users, frequency="weekly", started_at=started_at)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    now = datetime.now(timezone.utc)
    # Just became due, grace window still open
    obligation.status = "scheduled"
    obligation.due_at = now - timedelta(hours=1)
    obligation.grace_until = now + timedelta(hours=47)
    await db.flush()

    await advance_due_states(db, now=now, limit=100)
    ob = await repository.get_obligation(db, obligation.id)
    assert ob.status == "due"  # must NOT chain to grace in the same pass

    due_events = (
        (
            await db.execute(
                select(OutboxEvent).where(
                    OutboxEvent.event_type.startswith("contribution.obligation_due")
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(due_events) >= 1

    await advance_due_states(db, now=now, limit=100)
    ob = await repository.get_obligation(db, obligation.id)
    assert ob.status == "grace_period"

    later = obligation.grace_until + timedelta(minutes=1)
    await advance_due_states(db, now=later, limit=100)
    ob = await repository.get_obligation(db, obligation.id)
    assert ob.status == "late"
    assert ob.late_at is not None
    await db.commit()


async def test_deadline_late_then_missed_applies_penalties(db):
    users = [await make_user(db, f"L{i}") for i in range(2)]
    started_at = datetime.now(timezone.utc) - timedelta(days=3)
    circle, memberships = await make_plan(db, users, frequency="weekly", started_at=started_at)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    now = datetime.now(timezone.utc)
    assert await advance_due_states(db, now=now, limit=100) == len(obligations)
    await db.flush()
    ob = await repository.get_obligation(db, obligation.id)
    assert ob.status == "late"
    assert ob.late_at is not None

    late_penalties = await repository.list_obligation_penalties(db, obligation.id)
    assert len(late_penalties) == 1
    assert late_penalties[0].penalty_type == "late"
    assert late_penalties[0].amount_minor == 50000  # config default 500.00

    # Second sweep moves late -> missed (24h after grace/1 day later) and applies missed penalty.
    assert await advance_due_states(db, now=now, limit=100) == len(obligations)
    ob = await repository.get_obligation(db, obligation.id)
    assert ob.status == "missed"
    assert ob.missed_at is not None

    penalties = await repository.list_obligation_penalties(db, obligation.id)
    assert {p.penalty_type for p in penalties} == {"late", "missed"}
    missed = next(p for p in penalties if p.penalty_type == "missed")
    assert missed.amount_minor == 100000  # config default 1000.00
    await db.commit()

    missed_facts = {
        r.event_type
        for r in (
            await db.execute(select(TrustEvent).where(TrustEvent.user_id == memberships[0].user_id))
        ).scalars()
    }
    assert "contribution.missed" in missed_facts


async def test_penalty_application_is_idempotent(db):
    users = [await make_user(db, f"I{i}") for i in range(2)]
    started_at = datetime.now(timezone.utc) - timedelta(days=3)
    circle, memberships = await make_plan(db, users, frequency="weekly", started_at=started_at)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    await advance_due_states(db, now=datetime.now(timezone.utc), limit=100)
    await advance_due_states(db, now=datetime.now(timezone.utc), limit=100)
    await db.flush()
    penalties = await repository.list_obligation_penalties(db, obligation.id)
    late = [p for p in penalties if p.penalty_type == "late"]
    assert len(late) == 1
    await db.commit()


async def test_full_and_partial_waiver_keep_penalty_immutable(db):
    users = [await make_user(db, f"W{i}") for i in range(2)]
    started_at = datetime.now(timezone.utc) - timedelta(days=3)
    circle, memberships = await make_plan(db, users, frequency="weekly", started_at=started_at)
    cycle1 = (await repository.list_cycles(db, circle.id))[0]
    obligations = await repository.list_cycle_obligations(db, cycle1.id)
    obligation = next(o for o in obligations if o.membership_id == memberships[0].id)

    await advance_due_states(db, now=datetime.now(timezone.utc), limit=100)
    penalties = await repository.list_obligation_penalties(db, obligation.id)
    late = next(p for p in penalties if p.penalty_type == "late")

    waived = await waive_penalty(
        db, penalty_id=late.id, actor_user_id=users[1].id, amount_minor=30000, reason="hardship"
    )
    assert waived.status == "partially_waived"
    assert waived.remaining_amount_minor == 20000
    assert waived.waived_amount_minor == 30000
    assert waived.waived_by == users[1].id
    await db.flush()

    fully = await waive_penalty(
        db, penalty_id=late.id, actor_user_id=users[1].id, reason="full waiver now"
    )
    assert fully.status == "waived"
    assert fully.remaining_amount_minor == 0
    assert fully.waived_amount_minor == 50000

    with pytest.raises(ContributionPenaltyInvalidState):
        await waive_penalty(db, penalty_id=late.id, actor_user_id=users[1].id, reason="too late")
    await db.commit()
