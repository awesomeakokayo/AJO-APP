"""Recommendation Engine public API.

Pure orchestration: candidate generation → eligibility → features → scoring →
diversification → explanation → persistence.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.circles.models import Circle
from app.recommendations.candidate import generate_candidates, filter_eligible
from app.recommendations.explanations import build_reasons
from app.recommendations.features import (
    extract_user_features,
    extract_circle_features,
    extract_relationship_features,
)
from app.recommendations.diversity import diversify
from app.recommendations.policy import RecommendationPolicy
from app.recommendations.repository import (
    get_active_policy,
    upsert_recommendation,
    add_feedback,
    get_recommendation,
)
from app.recommendations.scoring import calculate_components, rank_circles, MatchResult
from app.recommendations.schemas import RecommendationItem, RecommendationDetailResponse


async def get_recommended_circles(
    session: AsyncSession,
    user_id: UUID,
    *,
    limit: int = 10,
    policy: Optional[RecommendationPolicy] = None,
) -> list[RecommendationItem]:
    """Main entry point: get personalized circle recommendations for a user."""
    # Load policy
    if policy is None:
        db_policy = await get_active_policy(session)
        policy = (
            RecommendationPolicy.from_db(db_policy) if db_policy else RecommendationPolicy.default()
        )

    # 1. Candidate generation
    candidates = await generate_candidates(session, user_id, policy)

    # 2. Hard eligibility filter
    eligible = await filter_eligible(session, user_id, candidates, policy)

    if not eligible:
        return []

    # 3. Feature extraction (batched for user, per-circle for circles)
    user_features = await extract_user_features(session, user_id)

    circle_features = []
    relationship_features = []
    for circle in eligible:
        cf = await extract_circle_features(session, circle.id)
        rf = await extract_relationship_features(session, user_id, circle.id)
        circle_features.append((circle, cf))
        relationship_features.append((circle, rf))

    # 4. Scoring & ranking
    scored = []
    for (circle, cf), (_, rf) in zip(circle_features, relationship_features):
        components = calculate_components(user_features, cf, rf)
        match_result = MatchResult(
            match_score=0,  # Will be set by rank_circles
            confidence=0,
            components=components,
            policy_version=policy.version,
        )
        scored.append((match_result, cf))

    ranked = rank_circles(
        user_features,
        [(cf, rf) for (_, cf), (_, rf) in zip(circle_features, relationship_features)],
        policy,
    )

    # 5. Diversification
    diversified = diversify(ranked, policy)

    # 6. Persist snapshots + build response
    now = datetime.now(timezone.utc)

    results = []
    for rank, (match_result, circle) in enumerate(diversified, 1):
        # Build reasons
        # Find corresponding relationship
        rel = next(
            rf
            for (c, cf), (_, rf) in zip(circle_features, relationship_features)
            if c.id == circle.circle_id
        )
        positive, concerns = build_reasons(match_result.components, circle, rel)

        # Risk level for display
        risk_level = "LOW"
        if circle.circle_risk_score.available:
            rv = circle.circle_risk_score.value
            if rv < 30:
                risk_level = "MEDIUM"
            elif rv < 10:
                risk_level = "HIGH"

        # Format response
        item = RecommendationItem(
            circle_id=circle.circle_id,
            match_score=match_result.match_score,
            confidence=match_result.confidence,
            risk_level=risk_level,
            contribution_amount=str(circle.contribution_amount.value / 100 * 100000)
            if circle.contribution_amount.available
            else "0",
            frequency=circle.frequency.value if circle.frequency.available else "monthly",
            available_slots=int(circle.available_slots.value / 100 * 10)
            if circle.available_slots.available
            else 0,
            why_recommended=positive,
        )
        results.append(item)

        # Persist snapshot
        await upsert_recommendation(
            session=session,
            user_id=user_id,
            circle_id=circle.circle_id,
            match_score=match_result.match_score,
            confidence=match_result.confidence,
            rank=rank,
            policy_version=policy.version,
            reason_codes=[],  # Could populate with reason codes
            feature_snapshot_hash=None,
            now=now,
        )

    return results


async def get_recommendation_detail(
    session: AsyncSession,
    user_id: UUID,
    circle_id: UUID,
    policy: Optional[RecommendationPolicy] = None,
) -> Optional[RecommendationDetailResponse]:
    """Get detailed recommendation for a specific circle (re-checks eligibility)."""
    circle = await session.get(Circle, circle_id)
    if not circle:
        return None

    # Re-check eligibility
    from app.recommendations.candidate import filter_eligible

    eligible = await filter_eligible(
        session, user_id, [circle], policy or RecommendationPolicy.default()
    )
    if not eligible:
        return None

    if policy is None:
        db_policy = await get_active_policy(session)
        policy = (
            RecommendationPolicy.from_db(db_policy) if db_policy else RecommendationPolicy.default()
        )

    user_features = await extract_user_features(session, user_id)
    circle_features = await extract_circle_features(session, circle_id)
    relationship = await extract_relationship_features(session, user_id, circle_id)

    components = calculate_components(user_features, circle_features, relationship)

    # Compute match score for this circle
    match_score = sum(
        getattr(components, f) * policy.get_weight(f)
        for f in [
            "contribution_fit",
            "commitment_fit",
            "schedule_fit",
            "trust_fit",
            "risk_fit",
            "organizer_quality_fit",
            "circle_quality_fit",
            "mutual_member_fit",
            "location_fit",
        ]
    )
    match_score = max(0, min(100, int(round(match_score))))
    confidence = 80  # Simplified for detail view

    positive, concerns = build_reasons(components, circle_features, relationship)

    risk_level = "LOW"
    if circle_features.circle_risk_score.available:
        rv = circle_features.circle_risk_score.value
        if rv < 30:
            risk_level = "MEDIUM"
        elif rv < 10:
            risk_level = "HIGH"

    return RecommendationDetailResponse(
        circle_id=circle_id,
        match_score=match_score,
        confidence=confidence,
        risk_level=risk_level,
        contribution_amount=str(circle.contribution_amount),
        frequency=circle.frequency.value if circle.frequency else "monthly",
        available_slots=max(0, circle.max_members - circle.member_count)
        if hasattr(circle, "member_count")
        else 0,
        why_recommended=positive,
        concerns=concerns,
        circle_name=circle.name,
        circle_type=circle.type.value if hasattr(circle.type, "value") else str(circle.type),
        circle_status=circle.status.value
        if hasattr(circle.status, "value")
        else str(circle.status),
        mutual_connections=int(relationship.mutual_member_count.value / 20)
        if relationship.mutual_member_count.available
        else 0,
        policy_version=policy.version,
        generated_at=datetime.now(timezone.utc),
    )


async def record_recommendation_feedback(
    session: AsyncSession,
    user_id: UUID,
    circle_id: UUID,
    feedback_type: str,
    reason: Optional[str] = None,
) -> bool:
    """Record user feedback on a recommendation."""
    # Get latest recommendation for this user/circle
    rec = await get_recommendation(session, user_id, circle_id, "recommendation_v1")

    await add_feedback(
        session=session,
        user_id=user_id,
        circle_id=circle_id,
        feedback_type=feedback_type,
        reason=reason,
        recommendation_id=rec.id if rec else None,
    )
    return True


async def refresh_user_recommendations(
    session: AsyncSession,
    user_id: UUID,
) -> list[RecommendationItem]:
    """Force refresh recommendations for a user (invalidates cache)."""
    # In real implementation, this would clear Redis cache
    # For now, just regenerate
    return await get_recommended_circles(session, user_id)


async def invalidate_user_recommendations(user_id: UUID) -> None:
    """Invalidate cached recommendations for a user (called by event subscribers)."""
    # Placeholder for Redis cache invalidation
    pass


async def invalidate_circle_recommendations(circle_id: UUID) -> None:
    """Invalidate cached recommendations involving a circle."""
    # Placeholder for Redis cache invalidation
    pass
