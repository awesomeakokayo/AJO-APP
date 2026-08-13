"""Candidate generation and hard eligibility filtering.

Pipeline: All public circles → DB eligibility filtering → Candidate pool → Scoring.
"""

from typing import Sequence
from uuid import UUID

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.circles.constants import (
    CIRCLE_STATUS_ACTIVE,
    CIRCLE_STATUS_READY,
    CIRCLE_TYPE_PUBLIC,
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_PENDING,
    OCCUPIED_MEMBERSHIP_STATUSES,
)
from app.circles.models import Circle, CircleMembership
from app.recommendations.policy import RecommendationPolicy


async def generate_candidates(
    session: AsyncSession,
    user_id: UUID,
    policy: RecommendationPolicy,
) -> Sequence[Circle]:
    """Generate eligible candidate circles for a user.

    Applies hard eligibility filters in SQL (fast, bounded).
    Returns up to `policy.candidate_pool_size` circles.
    """
    # Subquery: circles where user is already an active/pending member
    user_circles_subq = (
        select(CircleMembership.circle_id)
        .where(
            CircleMembership.user_id == user_id,
            CircleMembership.status.in_([MEMBERSHIP_ACTIVE, MEMBERSHIP_PENDING]),
        )
        .subquery()
    )

    # Subquery: circles where user has open join request
    # (join requests table exists but we'll filter via membership status for simplicity)

    # Subquery: occupied slot count per circle
    occupied_subq = (
        select(
            CircleMembership.circle_id,
            func.count(CircleMembership.id).label("occupied_count"),
        )
        .where(CircleMembership.status.in_(OCCUPIED_MEMBERSHIP_STATUSES))
        .group_by(CircleMembership.circle_id)
        .subquery()
    )

    # Main query: public circles accepting members
    stmt = (
        select(Circle)
        .outerjoin(occupied_subq, Circle.id == occupied_subq.c.circle_id)
        .where(
            Circle.type == CIRCLE_TYPE_PUBLIC,
            Circle.status.in_([CIRCLE_STATUS_ACTIVE, CIRCLE_STATUS_READY]),
            Circle.id.not_in(select(user_circles_subq.c.circle_id)),
            # Capacity check
            (occupied_subq.c.occupied_count < Circle.max_members)
            | (occupied_subq.c.occupied_count.is_(None)),
            # Trust minimum - will be joined with user trust in Python for flexibility
            # (or could push to SQL if we join TrustProfile)
        )
        .order_by(Circle.created_at.desc())
        .limit(policy.candidate_pool_size)
    )

    result = await session.execute(stmt)
    return result.scalars().all()


async def filter_eligible(
    session: AsyncSession,
    user_id: UUID,
    candidates: Sequence[Circle],
    policy: RecommendationPolicy,
) -> Sequence[Circle]:
    """Apply remaining eligibility checks that need user context.

    Runs after candidate generation. Returns circles passing all hard filters.
    """
    # Get user trust level and risk score
    from app.users.models import TrustProfile, User

    trust_profile = await session.execute(
        select(TrustProfile).where(TrustProfile.user_id == user_id)
    )
    tp = trust_profile.scalars().first()
    user_trust_level = tp.trust_level if tp else 0

    user = await session.get(User, user_id)
    user_risk_score = user.risk_score if user else 0.0

    eligible = []
    for circle in candidates:
        # Trust minimum
        if user_trust_level < circle.trust_minimum:
            continue

        # Risk gate - configurable threshold
        from app.risk.constants import RISK_CRITICAL

        risk_level = _risk_level_from_score(user_risk_score)
        if risk_level == RISK_CRITICAL:
            continue

        # Contribution amount sanity - user's observed range
        # (Soft filter, push to feature layer; but we can do basic bounds here)

        # Circle must be joinable (status)
        if circle.status not in (CIRCLE_STATUS_ACTIVE, CIRCLE_STATUS_READY):
            continue

        # Private circles already filtered out in candidate generation

        eligible.append(circle)

    return eligible


def _risk_level_from_score(score: float) -> str:
    """Map risk score to level (copied from risk constants)."""
    if score < 0.35:
        return "low"
    if score < 0.65:
        return "medium"
    if score < 0.85:
        return "high"
    return "critical"


async def count_active_memberships(session: AsyncSession, user_id: UUID) -> int:
    """Count user's active memberships (for commitment calculation)."""
    result = await session.execute(
        select(func.count())
        .select_from(CircleMembership)
        .join(Circle, Circle.id == CircleMembership.circle_id)
        .where(
            CircleMembership.user_id == user_id,
            CircleMembership.status == MEMBERSHIP_ACTIVE,
            Circle.status == CIRCLE_STATUS_ACTIVE,
        )
    )
    return result.scalar() or 0
