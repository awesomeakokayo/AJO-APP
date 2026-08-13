"""Data access for the Recommendation Engine.

All reads/writes go through these helpers so the service layer stays
persistence-agnostic and transaction boundaries are clear.
"""

from datetime import datetime, timezone
from typing import Sequence
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.recommendations.models import (
    Recommendation,
    RecommendationPolicy,
    RecommendationFeedback,
)


async def get_active_policy(session: AsyncSession) -> RecommendationPolicy | None:
    """Get the currently active recommendation policy."""
    result = await session.execute(
        select(RecommendationPolicy)
        .where(RecommendationPolicy.is_active)
        .order_by(RecommendationPolicy.created_at.desc())
        .limit(1)
    )
    return result.scalars().first()


async def get_policy_by_version(session: AsyncSession, version: str) -> RecommendationPolicy | None:
    result = await session.execute(
        select(RecommendationPolicy).where(RecommendationPolicy.version == version)
    )
    return result.scalars().first()


async def upsert_policy(
    session: AsyncSession,
    *,
    version: str,
    weights: dict,
    max_results: int,
    candidate_pool_size: int,
    max_per_organizer: int,
    freshness_minutes: int,
    min_confidence_threshold: float,
    diversity_enabled: bool,
    created_by: UUID | None = None,
    now: datetime | None = None,
) -> RecommendationPolicy:
    """Insert or replace a policy version. Only one active at a time."""
    now = now or datetime.now(timezone.utc)
    # Deactivate others
    await session.execute(
        sa.update(RecommendationPolicy)
        .where(RecommendationPolicy.is_active)
        .values(is_active=False)
    )
    policy = RecommendationPolicy(
        version=version,
        is_active=True,
        weights=weights,
        max_results=max_results,
        candidate_pool_size=candidate_pool_size,
        max_per_organizer=max_per_organizer,
        freshness_minutes=freshness_minutes,
        min_confidence_threshold=min_confidence_threshold,
        diversity_enabled=diversity_enabled,
        created_at=now,
        created_by=created_by,
    )
    session.add(policy)
    return policy


async def get_recommendations_for_user(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 10,
    policy_version: str | None = None,
) -> Sequence[Recommendation]:
    """Get latest recommendations for a user (optionally filtered by policy)."""
    stmt = (
        select(Recommendation)
        .where(Recommendation.user_id == user_id)
        .order_by(Recommendation.rank.asc())
        .limit(limit)
    )
    if policy_version:
        stmt = stmt.where(Recommendation.policy_version == policy_version)
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_recommendation(
    session: AsyncSession, user_id: UUID, circle_id: UUID, policy_version: str
) -> Recommendation | None:
    """Get a specific recommendation snapshot."""
    result = await session.execute(
        select(Recommendation).where(
            Recommendation.user_id == user_id,
            Recommendation.circle_id == circle_id,
            Recommendation.policy_version == policy_version,
        )
    )
    return result.scalars().first()


async def upsert_recommendation(
    session: AsyncSession,
    *,
    user_id: UUID,
    circle_id: UUID,
    match_score: int,
    confidence: int,
    rank: int,
    policy_version: str,
    reason_codes: list[str],
    feature_snapshot_hash: str | None,
    now: datetime | None = None,
) -> Recommendation:
    """Persist a recommendation snapshot (replaces same-key row within policy)."""
    now = now or datetime.now(timezone.utc)
    await session.execute(
        delete(Recommendation).where(
            Recommendation.user_id == user_id,
            Recommendation.circle_id == circle_id,
            Recommendation.policy_version == policy_version,
        )
    )
    rec = Recommendation(
        user_id=user_id,
        circle_id=circle_id,
        match_score=match_score,
        confidence=confidence,
        rank=rank,
        policy_version=policy_version,
        reason_codes=reason_codes,
        feature_snapshot_hash=feature_snapshot_hash,
        generated_at=now,
        expires_at=now,  # Will be set by service with policy freshness
    )
    session.add(rec)
    return rec


async def add_feedback(
    session: AsyncSession,
    *,
    user_id: UUID,
    circle_id: UUID,
    feedback_type: str,
    reason: str | None = None,
    recommendation_id: UUID | None = None,
    now: datetime | None = None,
) -> RecommendationFeedback:
    """Record user feedback on a recommendation."""
    now = now or datetime.now(timezone.utc)
    fb = RecommendationFeedback(
        user_id=user_id,
        circle_id=circle_id,
        recommendation_id=recommendation_id,
        feedback_type=feedback_type,
        reason=reason,
        created_at=now,
    )
    session.add(fb)
    return fb


async def get_feedback_for_user(
    session: AsyncSession, user_id: UUID, *, limit: int = 100
) -> Sequence[RecommendationFeedback]:
    result = await session.execute(
        select(RecommendationFeedback)
        .where(RecommendationFeedback.user_id == user_id)
        .order_by(RecommendationFeedback.created_at.desc())
        .limit(limit)
    )
    return result.scalars().all()


async def has_feedback(
    session: AsyncSession, user_id: UUID, circle_id: UUID, feedback_type: str
) -> bool:
    """Check if user already gave this feedback type for this circle."""
    result = await session.execute(
        select(RecommendationFeedback.id).where(
            RecommendationFeedback.user_id == user_id,
            RecommendationFeedback.circle_id == circle_id,
            RecommendationFeedback.feedback_type == feedback_type,
        )
    )
    return result.scalars().first() is not None


async def cleanup_expired_recommendations(session: AsyncSession) -> int:
    """Delete recommendations past their expiry. Returns count deleted."""
    now = datetime.now(timezone.utc)
    result = await session.execute(delete(Recommendation).where(Recommendation.expires_at < now))
    return result.rowcount or 0
