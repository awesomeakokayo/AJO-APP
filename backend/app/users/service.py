import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.core.exceptions import NotFoundException
from app.users.models import TrustEvent, TrustProfile


async def get_user_profile(user_id: uuid.UUID, session: AsyncSession) -> User:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")
    return user


async def get_trust_profile(user_id: uuid.UUID, session: AsyncSession) -> TrustProfile:
    result = await session.execute(select(TrustProfile).where(TrustProfile.user_id == user_id))
    profile = result.scalar_one_or_none()
    if not profile:
        raise NotFoundException("Trust profile not found")
    return profile


async def recalculate_trust_level(user_id: uuid.UUID, session: AsyncSession) -> int:
    profile_result = await session.execute(
        select(TrustProfile).where(TrustProfile.user_id == user_id)
    )
    profile = profile_result.scalar_one_or_none()
    if not profile:
        raise NotFoundException("Trust profile not found")

    events_result = await session.execute(
        select(TrustEvent).where(TrustEvent.user_id == user_id).order_by(TrustEvent.created_at)
    )
    events = events_result.scalars().all()

    score = 0.0
    for event in events:
        if event.direction == "increase":
            score += event.weight
        else:
            score -= event.weight

    score = max(0.0, min(5.0, score))
    profile.overall_trust_index = score

    user_result = await session.execute(select(User).where(User.id == user_id))
    user = user_result.scalar_one_or_none()

    # Phone-first onboarding: a verified phone is the entry credential, so it
    # alone floors the trust level at 1. Email (optional, added later) no
    # longer gates the base level.
    if user and user.phone_verified_at:
        base = 1
    else:
        base = 0

    if score >= 4.5:
        new_level = 5
    elif score >= 3.5:
        new_level = 4
    elif score >= 2.5:
        new_level = 3
    elif score >= 1.5:
        new_level = 2
    elif score >= 0.5 or base > 0:
        new_level = 1
    else:
        new_level = 0

    new_level = max(base, new_level)
    profile.trust_level = new_level
    profile.last_recalculated_at = datetime.now(timezone.utc)
    await session.flush()

    return new_level
