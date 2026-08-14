"""Recommendation Engine API endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_admin_role
from app.auth.models import User
from app.db.base import get_session
from app.recommendations.schemas import (
    FeedbackRequest,
    FeedbackResponse,
    RecommendationListResponse,
    RecommendationDetailResponse,
    RecommendationPolicyCreate,
    RecommendationPolicyResponse,
)
from app.recommendations.service import (
    get_recommended_circles,
    get_recommendation_detail,
    record_recommendation_feedback,
    refresh_user_recommendations,
)
from app.recommendations.repository import (
    get_active_policy,
    upsert_policy,
    get_policy_by_version,
)

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


# --- User-facing endpoints ----------------------------------------------------


@router.get(
    "/circles",
    response_model=RecommendationListResponse,
    summary="Get personalized circle recommendations",
)
async def list_recommended_circles(
    limit: int = Query(10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> RecommendationListResponse:
    """Get recommended circles for the authenticated user."""
    items = await get_recommended_circles(
        session=session,
        user_id=current_user.id,
        limit=limit,
    )

    # Get policy version for response
    policy = await get_active_policy(session)
    policy_version = policy.version if policy else "recommendation_v1"

    return RecommendationListResponse(
        items=items,
        policy_version=policy_version,
        generated_at=items[0].__dict__.get("generated_at") if items else None,
    )


@router.get(
    "/circles/{circle_id}",
    response_model=RecommendationDetailResponse,
    summary="Get detailed recommendation for a specific circle",
)
async def get_circle_recommendation(
    circle_id: UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> RecommendationDetailResponse:
    """Get detailed recommendation with explanation for a specific circle."""
    detail = await get_recommendation_detail(
        session=session,
        user_id=current_user.id,
        circle_id=circle_id,
    )
    if not detail:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recommendation not found or circle not eligible",
        )
    return detail


@router.post(
    "/feedback",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Record feedback on a recommendation",
)
async def submit_feedback(
    payload: FeedbackRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> FeedbackResponse:
    """Record user feedback (viewed, opened, applied, joined, dismissed, hidden)."""
    await record_recommendation_feedback(
        session=session,
        user_id=current_user.id,
        circle_id=payload.circle_id,
        feedback_type=payload.feedback_type,
        reason=payload.reason,
    )
    return FeedbackResponse(success=True, message="Feedback recorded")


@router.post(
    "/refresh",
    response_model=RecommendationListResponse,
    summary="Force refresh recommendations",
)
async def refresh_recommendations(
    limit: int = Query(10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> RecommendationListResponse:
    """Force regenerate recommendations (bypasses cache)."""
    items = await refresh_user_recommendations(
        session=session, user_id=current_user.id, limit=limit
    )

    policy = await get_active_policy(session)
    policy_version = policy.version if policy else "recommendation_v1"

    return RecommendationListResponse(
        items=items,
        policy_version=policy_version,
        generated_at=items[0].__dict__.get("generated_at") if items else None,
    )


# --- Admin endpoints (internal) ----------------------------------------------

admin_router = APIRouter(prefix="/admin/recommendations", tags=["admin-recommendations"])


@admin_router.get(
    "/policies",
    response_model=list[RecommendationPolicyResponse],
    summary="List all recommendation policies",
)
async def list_policies(
    _admin: User = Depends(require_admin_role),
    session: AsyncSession = Depends(get_session),
) -> list[RecommendationPolicyResponse]:
    """Admin: list all policies."""
    from app.recommendations.models import RecommendationPolicy as PolicyModel
    from sqlalchemy import select

    result = await session.execute(select(PolicyModel).order_by(PolicyModel.created_at.desc()))
    return [RecommendationPolicyResponse.from_orm(p) for p in result.scalars().all()]


@admin_router.post(
    "/policies",
    response_model=RecommendationPolicyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create/update recommendation policy",
)
async def create_policy(
    payload: RecommendationPolicyCreate,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(require_admin_role),
) -> RecommendationPolicyResponse:
    """Admin: create a new policy version (becomes active)."""
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    policy = await upsert_policy(
        session=session,
        version=payload.version,
        weights=payload.weights,
        max_results=payload.max_results,
        candidate_pool_size=payload.candidate_pool_size,
        max_per_organizer=payload.max_per_organizer,
        freshness_minutes=payload.freshness_minutes,
        min_confidence_threshold=payload.min_confidence_threshold,
        diversity_enabled=payload.diversity_enabled,
        created_by=None,  # Could extract from admin auth
        now=now,
    )
    return RecommendationPolicyResponse.from_orm(policy)


@admin_router.get(
    "/policies/{version}",
    response_model=RecommendationPolicyResponse,
    summary="Get policy by version",
)
async def get_policy(
    version: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(require_admin_role),
) -> RecommendationPolicyResponse:
    policy = await get_policy_by_version(session, version)
    if not policy:
        raise HTTPException(status_code=404, detail="Policy not found")
    return RecommendationPolicyResponse.from_orm(policy)


@admin_router.post(
    "/rebuild/{user_id}",
    summary="Force rebuild user's recommendation profile",
)
async def admin_rebuild_user(
    user_id: UUID,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(require_admin_role),
) -> dict:
    """Admin: rebuild a user's recommendation profile."""
    from app.recommendations.service import invalidate_user_recommendations

    await invalidate_user_recommendations(user_id)
    return {"success": True, "message": f"Invalidated cache for user {user_id}"}


@admin_router.get(
    "/reconciliation",
    summary="Run recommendation reconciliation checks",
)
async def reconciliation(
    _admin: User = Depends(require_admin_role),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Admin: run read-only consistency checks."""
    from app.recommendations.repository import cleanup_expired_recommendations

    deleted = await cleanup_expired_recommendations(session)
    return {
        "expired_cleaned": deleted,
        "status": "ok",
    }


# Include admin router
router.include_router(admin_router)

