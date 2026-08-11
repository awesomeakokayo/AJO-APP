"""Data access for the circles bounded context.

All reads/writes go through these helpers so the service layer stays
persistence-agnostic and transaction boundaries are clear. Mutating helpers
only stage rows on the session; the caller commits through the request-scoped
get_session dependency.
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.circles.constants import (
    CONTRIBUTING_MEMBERSHIP_STATUSES,
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_COMPLETED,
    MEMBERSHIP_LEFT,
    MEMBERSHIP_REMOVED,
    OCCUPIED_MEMBERSHIP_STATUSES,
)
from app.circles.models import (
    Circle,
    CircleActivity,
    CircleAudit,
    CircleInvitation,
    CircleJoinRequest,
    CircleMembership,
    CircleRules,
    CircleSettings,
    ContributionSchedule,
)

# ---------------------------------------------------------------------- circles


async def get_circle(session: AsyncSession, circle_id: UUID) -> Circle | None:
    result = await session.execute(select(Circle).where(Circle.id == circle_id))
    return result.scalar_one_or_none()


async def get_circle_by_code(session: AsyncSession, code: str) -> Circle | None:
    """Find the *active* circle whose live invitation carries the code."""
    result = await session.execute(
        select(Circle)
        .join(CircleInvitation, CircleInvitation.circle_id == Circle.id)
        .where(CircleInvitation.code == code.upper())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def list_circles_for_user(
    session: AsyncSession, user_id: UUID, *, limit: int = 50, offset: int = 0
) -> list[Circle]:
    result = await session.execute(
        select(Circle)
        .join(CircleMembership, CircleMembership.circle_id == Circle.id)
        .where(CircleMembership.user_id == user_id)
        .order_by(Circle.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().fetchall())


async def list_my_memberships(
    session: AsyncSession, user_id: UUID, *, limit: int = 50, offset: int = 0
) -> list[CircleMembership]:
    result = await session.execute(
        select(CircleMembership)
        .where(CircleMembership.user_id == user_id)
        .order_by(CircleMembership.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars().fetchall())


# ------------------------------------------------------------- memberships


async def get_membership(
    session: AsyncSession, circle_id: UUID, user_id: UUID
) -> CircleMembership | None:
    result = await session.execute(
        select(CircleMembership).where(
            CircleMembership.circle_id == circle_id,
            CircleMembership.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def get_membership_by_id(
    session: AsyncSession, membership_id: UUID
) -> CircleMembership | None:
    result = await session.execute(
        select(CircleMembership).where(CircleMembership.id == membership_id)
    )
    return result.scalar_one_or_none()


async def get_memberships(session: AsyncSession, circle_id: UUID) -> list[CircleMembership]:
    result = await session.execute(
        select(CircleMembership)
        .where(CircleMembership.circle_id == circle_id)
        .order_by(CircleMembership.created_at)
    )
    return list(result.scalars().fetchall())


async def get_contributing_memberships(
    session: AsyncSession, circle_id: UUID
) -> list[CircleMembership]:
    result = await session.execute(
        select(CircleMembership).where(
            CircleMembership.circle_id == circle_id,
            CircleMembership.status.in_(CONTRIBUTING_MEMBERSHIP_STATUSES),
        )
    )
    return list(result.scalars().fetchall())


async def count_occupied_slots(
    session: AsyncSession, circle_id: UUID, *, exclude_membership_id: UUID | None = None
) -> int:
    stmt = select(func.count(CircleMembership.id)).where(
        CircleMembership.circle_id == circle_id,
        CircleMembership.status.in_(OCCUPIED_MEMBERSHIP_STATUSES),
    )
    if exclude_membership_id is not None:
        stmt = stmt.where(CircleMembership.id != exclude_membership_id)
    result = await session.execute(stmt)
    return int(result.scalar_one())


async def latest_membership_for_user(
    session: AsyncSession, user_id: UUID
) -> CircleMembership | None:
    result = await session.execute(
        select(CircleMembership)
        .where(CircleMembership.user_id == user_id)
        .order_by(CircleMembership.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def is_member(session: AsyncSession, circle_id: UUID, user_id: UUID) -> bool:
    return await get_membership(session, circle_id, user_id) is not None


# ------------------------------------------------------------- invitations


async def get_invitation(session: AsyncSession, invitation_id: UUID) -> CircleInvitation | None:
    result = await session.execute(
        select(CircleInvitation).where(CircleInvitation.id == invitation_id)
    )
    return result.scalar_one_or_none()


async def get_invitation_by_code(session: AsyncSession, code: str) -> CircleInvitation | None:
    result = await session.execute(
        select(CircleInvitation).where(CircleInvitation.code == code.upper())
    )
    return result.scalar_one_or_none()


async def get_pending_invitation_for_user(
    session: AsyncSession, circle_id: UUID, user_id: UUID
) -> CircleInvitation | None:
    result = await session.execute(
        select(CircleInvitation).where(
            CircleInvitation.circle_id == circle_id,
            CircleInvitation.invitee_user_id == user_id,
            CircleInvitation.status == "active",
        )
    )
    return result.scalar_one_or_none()


async def get_pending_invitation_for_circle(
    session: AsyncSession, circle_id: UUID
) -> CircleInvitation | None:
    """Most recent active (un-redeemed) invitation for a circle."""
    result = await session.execute(
        select(CircleInvitation)
        .where(CircleInvitation.circle_id == circle_id, CircleInvitation.status == "active")
        .order_by(CircleInvitation.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def get_open_exit_review(
    session: AsyncSession, circle_id: UUID, membership_id: UUID
) -> CircleAudit | None:
    """Find an open (undecided) exit review for a membership.

    Exit reviews are recorded as CircleAudit rows with action 'exit.requested'.
    A follow-up 'exit.approved' / 'exit.rejected' audit row for the same
    membership closes the review.
    """
    reviews = await session.execute(
        select(CircleAudit).where(
            CircleAudit.circle_id == circle_id,
            CircleAudit.entity_type == "membership",
            CircleAudit.entity_id == membership_id,
            CircleAudit.action == "exit.requested",
        )
    )
    for row in reviews.scalars().fetchall():
        decision = await session.execute(
            select(CircleAudit).where(
                CircleAudit.circle_id == circle_id,
                CircleAudit.entity_type == "membership",
                CircleAudit.entity_id == membership_id,
                CircleAudit.action.in_(("exit.approved", "exit.rejected")),
                CircleAudit.created_at >= row.created_at,
            )
        )
        if decision.scalar_one_or_none() is None:
            return row
    return None


# ------------------------------------------------------------ join requests


async def get_join_request(
    session: AsyncSession, join_request_id: UUID
) -> CircleJoinRequest | None:
    result = await session.execute(
        select(CircleJoinRequest).where(CircleJoinRequest.id == join_request_id)
    )
    return result.scalar_one_or_none()


async def get_open_join_request(
    session: AsyncSession, circle_id: UUID, user_id: UUID
) -> CircleJoinRequest | None:
    result = await session.execute(
        select(CircleJoinRequest).where(
            CircleJoinRequest.circle_id == circle_id,
            CircleJoinRequest.user_id == user_id,
            CircleJoinRequest.status.in_(("requested", "waitlisted")),
        )
    )
    return result.scalar_one_or_none()


async def list_join_requests(
    session: AsyncSession, circle_id: UUID, *, status: str | None = None
) -> list[CircleJoinRequest]:
    stmt = select(CircleJoinRequest).where(CircleJoinRequest.circle_id == circle_id)
    if status:
        stmt = stmt.where(CircleJoinRequest.status == status)
    stmt = stmt.order_by(CircleJoinRequest.created_at)
    result = await session.execute(stmt)
    return list(result.scalars().fetchall())


# ------------------------------------------------------------------- rules & settings


async def get_rules(
    session: AsyncSession, circle_id: UUID, version: int | None = None
) -> CircleRules | None:
    stmt = select(CircleRules).where(CircleRules.circle_id == circle_id)
    if version is not None:
        stmt = stmt.where(CircleRules.version == version)
    stmt = stmt.order_by(CircleRules.version.desc()).limit(1)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_latest_rules_version(session: AsyncSession, circle_id: UUID) -> int:
    result = await session.execute(
        select(func.max(CircleRules.version)).where(CircleRules.circle_id == circle_id)
    )
    return int(result.scalar_one() or 0)


async def get_settings(session: AsyncSession, circle_id: UUID) -> CircleSettings | None:
    result = await session.execute(
        select(CircleSettings).where(CircleSettings.circle_id == circle_id)
    )
    return result.scalar_one_or_none()


# ---------------------------------------------------------------- activity / audit


async def create_activity(
    session: AsyncSession,
    *,
    circle_id: UUID,
    actor_user_id: UUID | None,
    activity_type: str,
    message: str,
    details: str | None = None,
) -> CircleActivity:
    row = CircleActivity(
        circle_id=circle_id,
        actor_user_id=actor_user_id,
        activity_type=activity_type,
        message=message,
        metadata_=details,
    )
    session.add(row)
    return row


async def list_activities(
    session: AsyncSession, circle_id: UUID, *, limit: int = 50
) -> list[CircleActivity]:
    result = await session.execute(
        select(CircleActivity)
        .where(CircleActivity.circle_id == circle_id)
        .order_by(CircleActivity.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().fetchall())


async def record_audit(
    session: AsyncSession,
    *,
    circle_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id: UUID | None = None,
    reason: str | None = None,
    details: str | None = None,
    correlation_id: str | None = None,
) -> CircleAudit:
    row = CircleAudit(
        circle_id=circle_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        reason=reason,
        details=details,
        correlation_id=correlation_id,
    )
    session.add(row)
    return row


# --------------------------------------------------------------- schedules / "who got paid"


async def get_member_schedule(
    session: AsyncSession, membership_id: UUID, cycle: int
) -> ContributionSchedule | None:
    result = await session.execute(
        select(ContributionSchedule).where(
            ContributionSchedule.membership_id == membership_id,
            ContributionSchedule.cycle == cycle,
        )
    )
    return result.scalar_one_or_none()


async def list_schedules(
    session: AsyncSession, circle_id: UUID, *, cycle: int | None = None
) -> list[ContributionSchedule]:
    stmt = select(ContributionSchedule).where(ContributionSchedule.circle_id == circle_id)
    if cycle is not None:
        stmt = stmt.where(ContributionSchedule.cycle == cycle)
    stmt = stmt.order_by(ContributionSchedule.membership_id, ContributionSchedule.cycle)
    result = await session.execute(stmt)
    return list(result.scalars().fetchall())


# ------------------------------------------------------------------- terminal helpers


def _now() -> datetime:
    return datetime.now(timezone.utc)


def finalize_membership_status(membership: CircleMembership) -> str:
    """Map a membership to its terminal state at circle completion."""
    if membership.status in (MEMBERSHIP_LEFT, MEMBERSHIP_REMOVED):
        return membership.status
    return MEMBERSHIP_COMPLETED


def mark_membership_terminated(
    membership: CircleMembership, *, reason: str, status: str | None = None
) -> None:
    """Free a role/slot cleanly when a member leaves or is removed."""
    if status is not None:
        membership.status = status
    elif reason in ("left", "leaving"):
        membership.status = MEMBERSHIP_LEFT
    else:
        membership.status = MEMBERSHIP_REMOVED


STATUS_ACTIVE = MEMBERSHIP_ACTIVE
