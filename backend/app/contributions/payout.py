"""Payout orchestration: full-funding eligibility, funding allocations and
wallet-to-wallet execution.

Money movement contract (Phase 4):
  * Every contributor funds their OWN wallet by paying their contribution
    (PaymentIntent purpose=circle_contribution -> success -> own wallet credit).
  * There is NO circle escrow or pool wallet. A payout is the orchestration of
    N-1 internal wallet transfers from every contributing member (except the
    current recipient) to the recipient. The recipient's own contribution is
    deliberately NOT transferred back to themselves.

Full-funding semantics: a payout is eligible only when every obligation in the
cycle is PAID. If any obligation falls terminal without payment (missed /
cancelled), the payout is BLOCKED and the shortfall is never invented. Each
funding allocation is idempotent on (payout, contribution obligation) and its
wallet transfer carries an idempotency key, so a retry never double-moves
funds and partial execution is retried only for un-succeeded allocations.
"""

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.circles.models import CircleMembership
from app.contributions import events, repository
from app.contributions.constants import (
    ALLOCATION_FAILED,
    ALLOCATION_PENDING,
    ALLOCATION_SUCCEEDED,
    CYCLE_ACTIVE,
    CYCLE_PAYOUT_IN_PROGRESS,
    OBLIGATION_CANCELLED,
    OBLIGATION_MISSED,
    OBLIGATION_PAID,
    PAYOUT_BLOCKED,
    PAYOUT_COMPLETED,
    PAYOUT_ELIGIBLE,
    PAYOUT_FAILED,
    PAYOUT_FUNDING,
    PAYOUT_PARTIALLY_EXECUTED,
    PAYOUT_READY_FOR_COMPLETION,
    PAYOUT_SCHEDULED,
    PAYOUT_TRANSITIONS,
)
from app.contributions.exceptions import PayoutInvalidState, PayoutNotFound
from app.contributions.models import PayoutFundingAllocation, PayoutObligation
from app.core.logging_ import get_logger
from app.wallet.service import transfer_wallet

logger = get_logger(__name__)

_STARTABLE_FROM = (PAYOUT_ELIGIBLE, PAYOUT_PARTIALLY_EXECUTED, PAYOUT_FAILED, PAYOUT_FUNDING)


async def _payout_transition(payout: PayoutObligation, target: str) -> None:
    if target not in PAYOUT_TRANSITIONS.get(payout.status, set()):
        raise PayoutInvalidState(f"Cannot transition payout from {payout.status} to {target}")
    payout.status = target


def _is_terminal_unfunded(status: str) -> bool:
    return status in (OBLIGATION_MISSED, OBLIGATION_CANCELLED)


async def _ensure_funding_allocations(
    session: AsyncSession, payout: PayoutObligation, obligations: list, recipient_membership_id
) -> None:
    """Create one funding allocation per non-recipient paid obligation."""
    for obligation in obligations:
        if obligation.membership_id == recipient_membership_id:
            continue
        existing = await repository.get_funding_allocation(session, payout.id, obligation.id)
        if existing is not None:
            continue
        session.add(
            PayoutFundingAllocation(
                payout_obligation_id=payout.id,
                cycle_id=obligation.cycle_id,
                contribution_obligation_id=obligation.id,
                contributor_membership_id=obligation.membership_id,
                recipient_membership_id=recipient_membership_id,
                expected_amount_minor=obligation.amount_minor,
                status=ALLOCATION_PENDING,
            )
        )
    await session.flush()


async def evaluate_payout_eligibility(
    session: AsyncSession, *, cycle, now: datetime | None = None
) -> None:
    """Re-evaluate the payout for a cycle after a payment or a missed deadline.

    Idempotent: terminal-ish payout states are never re-entered.
    """
    now = now or datetime.now(timezone.utc)
    payout = await repository.get_payout_of_cycle(session, cycle.id)
    if payout is None:
        return
    if payout.status in (
        PAYOUT_ELIGIBLE,
        PAYOUT_FUNDING,
        PAYOUT_PARTIALLY_EXECUTED,
        PAYOUT_READY_FOR_COMPLETION,
        PAYOUT_FAILED,
    ):
        # A payout may have become eligible while its cycle was still
        # scheduled; once the cycle goes active, mirror that state.
        if payout.status != PAYOUT_FAILED and cycle.status == CYCLE_ACTIVE:
            cycle.status = CYCLE_PAYOUT_IN_PROGRESS
        return

    obligations = await repository.list_cycle_obligations(session, cycle.id)
    if not obligations:
        return

    if not all(o.status == OBLIGATION_PAID for o in obligations):
        if payout.status == PAYOUT_SCHEDULED and any(
            _is_terminal_unfunded(o.status) for o in obligations
        ):
            await _payout_transition(payout, PAYOUT_BLOCKED)
            await events.publish(
                session,
                events.EVENT_PAYOUT_FAILED,
                payload={
                    "payout_id": str(payout.id),
                    "cycle_id": str(cycle.id),
                    "reason": "funding condition can no longer be met",
                },
            )
        return

    await _ensure_funding_allocations(
        session, payout, obligations, recipient_membership_id=payout.membership_id
    )
    await _payout_transition(payout, PAYOUT_ELIGIBLE)
    payout.eligible_at = now

    if cycle.status == CYCLE_ACTIVE:
        cycle.status = CYCLE_PAYOUT_IN_PROGRESS

    await repository.audit(
        session, cycle.circle_id, events.EVENT_PAYOUT_ELIGIBLE, reason="full funding satisfied"
    )
    await events.publish(
        session,
        events.EVENT_PAYOUT_ELIGIBLE,
        payload={"payout_id": str(payout.id), "cycle_id": str(cycle.id)},
    )


async def initiate_payout(
    session: AsyncSession, *, payout_id, actor_user_id=None, now: datetime | None = None
) -> str:
    """Execute every unresolved funding allocation; return the payout status."""
    now = now or datetime.now(timezone.utc)
    payout = await repository.get_payout(session, payout_id)
    if payout is None:
        raise PayoutNotFound("Payout not found")
    if payout.status not in _STARTABLE_FROM:
        raise PayoutInvalidState(f"Payout is not startable from {payout.status}")

    if payout.status != PAYOUT_FUNDING:
        await _payout_transition(payout, PAYOUT_FUNDING)
    payout.initiated_at = now

    recipient = await session.get(CircleMembership, payout.membership_id)
    recipient_user_id = recipient.user_id if recipient else None

    allocations = await repository.list_payout_allocations(
        session, payout.id, statuses=(ALLOCATION_PENDING, ALLOCATION_FAILED)
    )
    for allocation in allocations:
        contributor = await session.get(CircleMembership, allocation.contributor_membership_id)
        if contributor is None or recipient_user_id is None:
            allocation.status = ALLOCATION_FAILED
            continue
        try:
            txn, _created = await transfer_wallet(
                session,
                from_user_id=contributor.user_id,
                to_user_id=recipient_user_id,
                amount_kobo=allocation.expected_amount_minor,
                currency=payout.currency,
                description=f"Ajo contribution payout {payout.id}",
                idempotency_key=f"contribution-payout:{payout.id}:{allocation.contribution_obligation_id}",
                created_by=actor_user_id,
                metadata={
                    "payout_obligation_id": str(payout.id),
                    "contribution_obligation_id": str(allocation.contribution_obligation_id),
                },
            )
            allocation.transferred_amount_minor = allocation.expected_amount_minor
            allocation.wallet_transaction_id = txn.id
            allocation.status = ALLOCATION_SUCCEEDED
            allocation.transferred_at = now
        except Exception as exc:  # noqa: BLE001 - isolate per-allocation failures
            allocation.status = ALLOCATION_FAILED
            logger.error(
                "Payout allocation failed: %s",
                exc,
                extra={
                    "payout_id": str(payout.id),
                    "allocation_id": str(allocation.id),
                },
            )

    return await _finalize_execution(session, payout)


async def _finalize_execution(session: AsyncSession, payout: PayoutObligation) -> str:
    """Classify the payout from the persisted allocation outcomes."""
    outcomes = [a.status for a in await repository.list_payout_allocations(session, payout.id)]
    succeeded = outcomes.count(ALLOCATION_SUCCEEDED)
    failed = outcomes.count(ALLOCATION_FAILED)
    pending = outcomes.count(ALLOCATION_PENDING)

    if failed == 0 and pending == 0 and succeeded > 0:
        await _payout_transition(payout, PAYOUT_READY_FOR_COMPLETION)
    elif succeeded > 0:
        await _payout_transition(payout, PAYOUT_PARTIALLY_EXECUTED)
    else:
        await _payout_transition(payout, PAYOUT_FAILED)
        await events.publish(
            session,
            events.EVENT_PAYOUT_FAILED,
            payload={"payout_id": str(payout.id), "status": payout.status},
        )
    await session.flush()
    return payout.status


async def complete_payout(
    session: AsyncSession, *, payout_id, now: datetime | None = None
) -> PayoutObligation:
    """Confirm the payout once every allocation is succeeded."""
    now = now or datetime.now(timezone.utc)
    payout = await repository.get_payout(session, payout_id)
    if payout is None:
        raise PayoutNotFound("Payout not found")
    if payout.status != PAYOUT_READY_FOR_COMPLETION:
        raise PayoutInvalidState(f"Payout is not ready for completion (status={payout.status})")

    allocations = await repository.list_payout_allocations(session, payout.id)
    if any(a.status != ALLOCATION_SUCCEEDED for a in allocations):
        raise PayoutInvalidState("Not every funding allocation is confirmed")

    await _payout_transition(payout, PAYOUT_COMPLETED)
    payout.completed_at = now

    recipient = await session.get(CircleMembership, payout.membership_id)
    if recipient is not None:
        from decimal import Decimal

        from app.circles import repository as circles_repository
        from app.circles.service import mark_membership_payout_received

        circle = await circles_repository.get_circle(session, payout.circle_id)
        if circle is not None:
            await mark_membership_payout_received(
                session, circle, recipient, Decimal(payout.net_amount_minor) / 100
            )

    await repository.audit(
        session, payout.circle_id, events.EVENT_PAYOUT_COMPLETED, reason="all allocations confirmed"
    )
    await events.publish(
        session,
        events.EVENT_PAYOUT_COMPLETED,
        payload={
            "payout_id": str(payout.id),
            "cycle_id": str(payout.cycle_id),
            "net_amount_minor": payout.net_amount_minor,
        },
    )
    return payout


async def process_payout(
    session: AsyncSession, *, payout_id, actor_user_id=None, now: datetime | None = None
) -> PayoutObligation:
    """Run a full execution pass: initiate transfers, then complete when ready."""
    payout = await repository.get_payout(session, payout_id)
    if payout is None:
        raise PayoutNotFound("Payout not found")
    if payout.status == PAYOUT_READY_FOR_COMPLETION:
        return await complete_payout(session, payout_id=payout_id, now=now)
    if payout.status in (PAYOUT_ELIGIBLE, PAYOUT_FUNDING, PAYOUT_PARTIALLY_EXECUTED, PAYOUT_FAILED):
        await initiate_payout(session, payout_id=payout_id, actor_user_id=actor_user_id, now=now)
    payout = await repository.get_payout(session, payout_id)
    if payout is not None and payout.status == PAYOUT_READY_FOR_COMPLETION:
        await complete_payout(session, payout_id=payout_id, now=now)
        payout = await repository.get_payout(session, payout_id)
    return payout
