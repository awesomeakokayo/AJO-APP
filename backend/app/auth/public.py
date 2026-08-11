"""
Public interface for the auth module.

Other modules (circles, wallet, notifications) may ONLY import from this file.
They must NOT import from app.auth.models, app.auth.service, or any other auth module.
"""

import uuid

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_trust_level
from app.auth.models import User
from app.db.base import get_session
from app.users.models import TrustProfile


async def get_user_trust_level(
    user_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> int:
    result = await session.execute(
        select(TrustProfile.trust_level).where(TrustProfile.user_id == user_id)
    )
    row = result.scalar_one_or_none()
    return row if row is not None else 0


async def get_user_public_profile(
    user_id: uuid.UUID, session: AsyncSession = Depends(get_session)
) -> dict:
    result = await session.execute(
        select(User, TrustProfile)
        .outerjoin(TrustProfile, TrustProfile.user_id == User.id)
        .where(User.id == user_id)
    )
    row = result.one_or_none()
    if not row:
        return {}
    user, profile = row
    return {
        "user_id": str(user.id),
        "full_name": user.full_name,
        "trust_level": profile.trust_level if profile else 0,
        "status": user.status,
        "member_since": str(user.created_at),
    }


require_min_trust_level = require_trust_level


__all__ = [
    "get_user_trust_level",
    "get_user_public_profile",
    "require_min_trust_level",
    "get_current_user",
]
