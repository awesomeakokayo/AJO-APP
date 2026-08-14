"""Contribution planning, exact-payment allocation, and due lifecycle.

The engine emits facts and orchestrates payouts through existing Wallet
services; it never writes the ledger or wallet balances directly.
"""

import calendar
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.circles.constants import FREQUENCY_BIWEEKLY, FREQUENCY_QUARTERLY, FREQUENCY_WEEKLY
from app.circles.models import Circle, CircleMembership
from app.circles.service import mark_membership_contributed
from app.contributions import events, repository
from app.contributions.constants import (
    CYCLE_ACTIVE,
    CYCLE_SCHEDULED,
    OBLIGATION_DUE,
    OBLIGATION_GRACE,
    OBLIGATION_LATE,
    OBLIGATION_MISSED,
    OBLIGATION_PAID,
    OBLIGATION_SCHEDULED,
    OBLIGATION_TRANSITIONS,
    PENALTY_LATE,
    PENALTY_MISSED,
)
from app.contributions.exceptions import (
    ContributionInvalidState,
    ContributionNotFound,
    ContributionPaymentMismatch,
)
from app.contributions.models import (
    ContributionCycle,
    ContributionObligation,
    ContributionPaymentAllocation,
    ContributionPlan,
    PayoutObligation,
)
from app.contributions.payout import evaluate_payout_eligibility
from app.contributions.penalties import apply_penalty
from app.payments.services.intents import create_payment_intent
from app.trust.publish import record_and_enqueue


def _minor(amount: Decimal) -> int:
    return int(amount * 100)


def _cycle_start(base: datetime, frequency: str, number: int, tz_name: str) -> datetime:
    local = base.astimezone(ZoneInfo(tz_name))
    if frequency == FREQUENCY_WEEKLY:
        return (local + timedelta(days=7 * (number - 1))).astimezone(timezone.utc)
    if frequency == FREQUENCY_BIWEEKLY:
        return (local + timedelta(days=14 * (number - 1))).astimezone(timezone.utc)
    months = (number - 1) * (3 if frequency == FREQUENCY_QUARTERLY else 1)
    month_index = local.month - 1 + months
    year, month = local.year + month_index // 12, month_index % 12 + 1
    day = min(local.day, calendar.monthrange(year, month)[1])
    return local.replace(year=year, month=month, day=day).astimezone(timezone.utc)


def _transition(obj, transitions, target: str):
    if target not in transitions.get(obj.status, set()):
        raise ContributionInvalidState(f"Cannot transition from {obj.status} to {target}")
    obj.status = target


async def activate_contribution_plan(session, circle: Circle) -> ContributionPlan:
    """Create one immutable plan snapshot and all deterministic obligations."""
    plan = await repository.get_plan(session, circle.id)
    if plan:
        return plan
    members = await _active_members(session, circle.id)
    if not members:
        raise ContributionInvalidState("An active circle needs contributing members")
    start = circle.started_at or datetime.now(timezone.utc)
    plan = ContributionPlan(
        circle_id=circle.id,
        rules_version=circle.rules_version,
        amount_minor=_minor(Decimal(circle.contribution_amount)),
        currency=circle.currency,
        frequency=circle.frequency,
        cycle_count=len(members),
        starts_at=start,
    )
    session.add(plan)
    await session.flush()
    for number in range(1, plan.cycle_count + 1):
        due_at = _cycle_start(start, plan.frequency, number, plan.timezone)
        next_due = _cycle_start(start, plan.frequency, number + 1, plan.timezone)
        cycle = ContributionCycle(
            circle_id=circle.id,
            plan_id=plan.id,
            number=number,
            starts_at=due_at,
            ends_at=next_due,
            status=CYCLE_ACTIVE if number == 1 else CYCLE_SCHEDULED,
        )
        session.add(cycle)
        await session.flush()
        payout_member = members[number - 1]
        session.add(
            PayoutObligation(
                circle_id=circle.id,
                cycle_id=cycle.id,
                membership_id=payout_member.id,
                payout_position=number,
                gross_amount_minor=plan.amount_minor * len(members),
                net_amount_minor=plan.amount_minor * len(members),
                currency=plan.currency,
            )
        )
        for member in members:
            session.add(
                ContributionObligation(
                    circle_id=circle.id,
                    cycle_id=cycle.id,
                    membership_id=member.id,
                    amount_minor=plan.amount_minor,
                    currency=plan.currency,
                    due_at=due_at,
                    grace_until=due_at + timedelta(hours=plan.grace_hours),
                )
            )
    await repository.audit(
        session, circle.id, "contribution.plan_created", reason="immutable plan snapshot created"
    )
    await events.publish(
        session,
        events.EVENT_PLAN_CREATED,
        payload={"circle_id": str(circle.id), "plan_id": str(plan.id), "cycles": plan.cycle_count},
    )
    return plan


async def create_obligation_payment_intent(
    session, *, obligation_id, user_id, idempotency_key=None
):
    obligation = await repository.get_obligation(session, obligation_id)
    if obligation is None:
        raise ContributionNotFound("Contribution obligation not found")
    member = await session.get(CircleMembership, obligation.membership_id)
    if member is None or member.user_id != user_id:
        raise ContributionNotFound("Contribution obligation not found")
    if obligation.status == OBLIGATION_PAID:
        raise ContributionInvalidState("Contribution is already paid")
    if obligation.payment_intent_id:
        from app.payments import repository as payment_repository

        return (
            await payment_repository.get_payment_intent(session, obligation.payment_intent_id),
            False,
        )
    intent, created = await create_payment_intent(
        session,
        user_id=user_id,
        amount_minor=obligation.amount_minor,
        currency=obligation.currency,
        purpose="circle_contribution",
        idempotency_key=idempotency_key or f"contribution:{obligation.id}",
        metadata={"contribution_obligation_id": str(obligation.id)},
    )
    obligation.payment_intent_id = intent.id
    return intent, created


def _classify_payment(obligation) -> str:
    """Map a confirmed payment to its single trust fact."""
    if obligation.missed_at:
        return "contribution.recovered"
    if obligation.paid_at <= obligation.due_at:
        return "contribution.paid_early"
    if obligation.paid_at <= obligation.grace_until:
        return "contribution.paid_on_time"
    return "contribution.paid_late"


async def _encumber_contribution(session, obligation, member) -> None:
    """Encumber the paid contribution in the member's own wallet.

    The funds stay in the member's wallet (no escrow, per the architecture)
    but an active Hold makes them unavailable for spending, so the payout can
    never be blocked by the member withdrawing the money first. The payout
    captures the hold against the recipient; the recipient's own hold is
    released on completion. Idempotent per (contribution_obligation).
    """
    from app.wallet.repository import get_default_wallet
    from app.wallet.service import create_hold

    wallet = await get_default_wallet(session, member.user_id, obligation.currency)
    if wallet is None:
        raise ContributionInvalidState(
            f"No {obligation.currency} wallet for user {member.user_id}; "
            "cannot encumber contribution funds"
        )
    await create_hold(
        session,
        wallet_id=wallet.id,
        amount_kobo=obligation.amount_minor,
        reason=f"Contribution obligation {obligation.id}",
        reference_type="contribution_obligation",
        reference_id=obligation.id,
        created_by=member.user_id,
        metadata={
            "circle_id": str(obligation.circle_id),
            "cycle_id": str(obligation.cycle_id),
        },
    )


async def apply_succeeded_payment(
    session, *, event_id: str, payment_intent_id, amount_minor: int, currency: str
):
    """Exactly-once subscriber entry point. Phase 5 supports exact payments only."""
    from app.contributions.models import ProcessedContributionEvent

    if await session.get(ProcessedContributionEvent, event_id):
        return None
    obligation = await repository.get_obligation_by_intent(session, payment_intent_id)
    if obligation is None:
        return None
    if amount_minor != obligation.amount_minor or currency != obligation.currency:
        raise ContributionPaymentMismatch(
            "Contribution allocations require the exact obligation amount and currency"
        )
    if obligation.status == OBLIGATION_PAID:
        session.add(
            ProcessedContributionEvent(event_id=event_id, event_type="payment.succeeded.v1")
        )
        return obligation

    allocation = ContributionPaymentAllocation(
        obligation_id=obligation.id, payment_intent_id=payment_intent_id, amount_minor=amount_minor
    )
    session.add(allocation)
    _transition(obligation, OBLIGATION_TRANSITIONS, OBLIGATION_PAID)
    now = datetime.now(timezone.utc)
    obligation.paid_at = now
    if obligation.missed_at:
        obligation.recovered_at = now
    session.add(ProcessedContributionEvent(event_id=event_id, event_type="payment.succeeded.v1"))

    member = await session.get(CircleMembership, obligation.membership_id)
    if member is not None:
        await mark_membership_contributed(session, obligation.circle_id, member)
        await record_and_enqueue(
            session,
            _classify_payment(obligation),
            user_id=member.user_id,
            source="contributions",
            reason="contribution payment",
            related_entity_ref=f"contribution_obligation:{obligation.id}",
            metadata={
                "circle_id": str(obligation.circle_id),
                "obligation_id": str(obligation.id),
                "amount_minor": amount_minor,
            },
        )
    else:
        # A paid obligation with no membership would make it impossible to
        # encumber the funds; fail closed instead of silently accepting the
        # payment without securing it.
        raise ContributionInvalidState(
            f"Membership {obligation.membership_id} missing for paid obligation {obligation.id}"
        )

    await _encumber_contribution(session, obligation, member)

    await repository.audit(
        session, obligation.circle_id, "contribution.paid", obligation_id=obligation.id
    )
    await events.publish(
        session,
        events.EVENT_PAID,
        payload={
            "obligation_id": str(obligation.id),
            "payment_intent_id": str(payment_intent_id),
            "amount_minor": amount_minor,
        },
    )

    cycle = await repository.get_cycle(session, obligation.cycle_id)
    if cycle is not None:
        await evaluate_payout_eligibility(session, cycle=cycle)
    return obligation


async def advance_due_states(session, *, now: datetime | None = None, limit: int = 200) -> int:
    now = now or datetime.now(timezone.utc)
    changed = 0
    for obligation in await repository.list_due_for_transition(session, now, limit):
        status_before = obligation.status

        if obligation.status == OBLIGATION_SCHEDULED and now >= obligation.due_at:
            _transition(obligation, OBLIGATION_TRANSITIONS, OBLIGATION_DUE)
            await events.publish(
                session,
                events.EVENT_OBLIGATION_DUE,
                payload={"obligation_id": str(obligation.id)},
            )

        # Advance in the same sweep ONLY when the next state's window has
        # already closed (catch-up). When the grace window is still open, an
        # obligation dwells in `due` for at least one sweep so the state is
        # observable/notifiable before it can enter `grace` or `late`.
        if obligation.status == OBLIGATION_DUE and now >= obligation.grace_until:
            _transition(obligation, OBLIGATION_TRANSITIONS, OBLIGATION_LATE)
            obligation.late_at = now
            await apply_penalty(
                session,
                obligation=obligation,
                penalty_type=PENALTY_LATE,
                reason="grace period elapsed",
            )
            await events.publish(
                session, events.EVENT_LATE, payload={"obligation_id": str(obligation.id)}
            )
        elif (
            obligation.status == OBLIGATION_DUE
            and now < obligation.grace_until
            and status_before == OBLIGATION_DUE
        ):
            # Due at the start of this sweep with the grace window still open:
            # enter grace. Just-due obligations (transitioned above) remain
            # `due` for this pass instead of chaining through.
            _transition(obligation, OBLIGATION_TRANSITIONS, OBLIGATION_GRACE)
            await events.publish(
                session,
                events.EVENT_OBLIGATION_GRACE,
                payload={"obligation_id": str(obligation.id)},
            )
        elif obligation.status == OBLIGATION_GRACE and now >= obligation.grace_until:
            _transition(obligation, OBLIGATION_TRANSITIONS, OBLIGATION_LATE)
            obligation.late_at = now
            await apply_penalty(
                session,
                obligation=obligation,
                penalty_type=PENALTY_LATE,
                reason="grace period elapsed",
            )
            await events.publish(
                session, events.EVENT_LATE, payload={"obligation_id": str(obligation.id)}
            )
        elif obligation.status == OBLIGATION_LATE and now >= obligation.grace_until + timedelta(
            days=1
        ):
            _transition(obligation, OBLIGATION_TRANSITIONS, OBLIGATION_MISSED)
            obligation.missed_at = now
            await apply_penalty(
                session,
                obligation=obligation,
                penalty_type=PENALTY_MISSED,
                reason="missed within late window",
            )
            member = await session.get(CircleMembership, obligation.membership_id)
            if member is not None:
                await record_and_enqueue(
                    session,
                    "contribution.missed",
                    user_id=member.user_id,
                    source="contributions",
                    reason="contribution missed",
                    related_entity_ref=f"contribution_obligation:{obligation.id}",
                    metadata={
                        "circle_id": str(obligation.circle_id),
                        "obligation_id": str(obligation.id),
                    },
                )
            await events.publish(
                session, events.EVENT_MISSED, payload={"obligation_id": str(obligation.id)}
            )
            cycle = await repository.get_cycle(session, obligation.cycle_id)
            if cycle is not None:
                await evaluate_payout_eligibility(session, cycle=cycle)
        changed += 1
    return changed


async def _active_members(session, circle_id):
    from sqlalchemy import select

    return list(
        (
            await session.execute(
                select(CircleMembership)
                .where(CircleMembership.circle_id == circle_id, CircleMembership.status == "active")
                .order_by(CircleMembership.joined_at, CircleMembership.id)
            )
        ).scalars()
    )
