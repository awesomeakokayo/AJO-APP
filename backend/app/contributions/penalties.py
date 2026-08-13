"""Contribution penalty application and organizer waivers.

Penalties are separate records from the contribution itself and never mutate
the base obligation. Application is idempotent (unique per obligation/type).
Once applied, a penalty is immutable except through a durable waiver that
records actor, reason, timestamps and the waived/remaining amounts.
"""

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.contributions import events, repository
from app.contributions.constants import (
    PENALTY_APPLIED,
    PENALTY_LATE,
    PENALTY_MISSED,
    PENALTY_PARTIALLY_WAIVED,
    PENALTY_WAIVED,
)
from app.contributions.exceptions import (
    ContributionPenaltyInvalidState,
    ContributionPenaltyNotFound,
)
from app.contributions.models import ContributionObligation, ContributionPenalty
from app.core import config
from app.core.logging_ import get_logger

logger = get_logger(__name__)


def _minor(amount: Decimal) -> int:
    return int(amount * 100)


def _penalty_amount(penalty_type: str) -> int:
    if penalty_type == PENALTY_LATE:
        major = config.settings.contribution_penalty_late_amount
    elif penalty_type == PENALTY_MISSED:
        major = config.settings.contribution_penalty_missed_amount
    else:
        raise ValueError(f"Unknown penalty type: {penalty_type}")
    return _minor(Decimal(major))


async def apply_penalty(
    session: AsyncSession,
    *,
    obligation: ContributionObligation,
    penalty_type: str,
    reason: str | None = None,
    now: datetime | None = None,
) -> ContributionPenalty | None:
    """Record one penalty for an obligation. Idempotent; None when disabled."""
    now = now or datetime.now(timezone.utc)
    existing = await repository.get_penalty_by_obligation_type(session, obligation.id, penalty_type)
    if existing is not None:
        return existing

    amount_minor = _penalty_amount(penalty_type)
    if amount_minor <= 0:  # product policy disables this penalty type
        return None

    penalty = ContributionPenalty(
        circle_id=obligation.circle_id,
        obligation_id=obligation.id,
        membership_id=obligation.membership_id,
        penalty_type=penalty_type,
        amount_minor=amount_minor,
        status=PENALTY_APPLIED,
        reason=reason,
        remaining_amount_minor=amount_minor,
    )
    session.add(penalty)
    await session.flush()

    await repository.audit(
        session,
        obligation.circle_id,
        events.EVENT_PENALTY_APPLIED,
        obligation_id=obligation.id,
        reason=reason or f"{penalty_type} penalty",
    )
    await events.publish(
        session,
        events.EVENT_PENALTY_APPLIED,
        payload={
            "obligation_id": str(obligation.id),
            "penalty_id": str(penalty.id),
            "penalty_type": penalty_type,
            "amount_minor": amount_minor,
        },
    )
    logger.info("Applied %s penalty %s to obligation %s", penalty_type, amount_minor, obligation.id)
    return penalty


async def waive_penalty(
    session: AsyncSession,
    *,
    penalty_id,
    actor_user_id,
    amount_minor: int | None = None,
    reason: str | None = None,
    now: datetime | None = None,
) -> ContributionPenalty:
    """Organizer waiver. Waives the full remaining amount unless capped."""
    now = now or datetime.now(timezone.utc)
    penalty = await repository.get_penalty(session, penalty_id)
    if penalty is None:
        raise ContributionPenaltyNotFound("Penalty not found")
    if penalty.status == PENALTY_WAIVED:
        raise ContributionPenaltyInvalidState("Penalty is already fully waived")

    remaining = penalty.remaining_amount_minor
    if amount_minor is None:
        amount_minor = remaining
    if amount_minor <= 0 or amount_minor > remaining:
        raise ContributionPenaltyInvalidState("Waiver amount must be in (0, remaining]")

    penalty.waived_amount_minor += amount_minor
    penalty.remaining_amount_minor -= amount_minor
    penalty.status = (
        PENALTY_WAIVED if penalty.remaining_amount_minor == 0 else PENALTY_PARTIALLY_WAIVED
    )
    penalty.waived_at = now
    penalty.waived_by = actor_user_id

    await repository.audit(
        session,
        penalty.circle_id,
        events.EVENT_PENALTY_WAIVED,
        obligation_id=penalty.obligation_id,
        reason=reason or f"waived {amount_minor} of {penalty.amount_minor}",
    )
    await events.publish(
        session,
        events.EVENT_PENALTY_WAIVED,
        payload={
            "penalty_id": str(penalty.id),
            "obligation_id": str(penalty.obligation_id),
            "penalty_type": penalty.penalty_type,
            "waived_amount_minor": amount_minor,
            "remaining_amount_minor": penalty.remaining_amount_minor,
        },
    )
    return penalty
