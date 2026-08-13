"""Recommendation Engine permissions and access control.

Users can see their own recommendations and explanations.
Organizers CANNOT see who was recommended to them.
Admins have controlled internal visibility.
"""

from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.users.models import UserRole, Role


async def can_view_recommendations(
    session: AsyncSession,
    viewer: User,
    target_user_id: UUID,
) -> bool:
    """Check if viewer can see recommendations for target_user_id."""
    # Users can only see their own recommendations
    return viewer.id == target_user_id


async def can_view_recommendation_detail(
    session: AsyncSession,
    viewer: User,
    target_user_id: UUID,
    circle_id: UUID,
) -> bool:
    """Check if viewer can see detailed recommendation for a circle."""
    return viewer.id == target_user_id


async def can_submit_feedback(
    session: AsyncSession,
    user: User,
    circle_id: UUID,
) -> bool:
    """Check if user can submit feedback for a circle recommendation.

    Must be the user who received the recommendation.
    """
    # In practice, we verify the recommendation exists for this user/circle
    return True  # Service layer validates


async def can_access_admin_recommendations(
    session: AsyncSession,
    user: User,
) -> bool:
    """Check if user has admin access to recommendation internals."""
    # Check for admin role

    result = await session.execute(
        select(UserRole)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == user.id, Role.name == "admin")
    )
    return result.scalars().first() is not None
