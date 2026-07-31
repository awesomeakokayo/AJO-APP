from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.security import decode_token
from app.db.base import get_session


async def get_current_user(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> User:
    auth_header = request.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        raise UnauthorizedException("Missing or invalid authorization header")

    token = auth_header.removeprefix("Bearer ").strip()
    try:
        payload = decode_token(token)
    except Exception:
        raise UnauthorizedException("Invalid or expired token")

    user_id = payload.get("sub")
    if not user_id:
        raise UnauthorizedException("Invalid token payload")

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise UnauthorizedException("User not found")

    if user.status in ("banned", "deactivated"):
        raise ForbiddenException("Account is not accessible")

    request.state.user = user
    request.state.token_payload = payload
    return user


def require_trust_level(min_level: int):
    async def _check(user: User = Depends(get_current_user)) -> User:
        trust_level = getattr(user, "trust_level", 0)
        if trust_level is None:
            trust_level = 0
        if trust_level < min_level:
            raise ForbiddenException(
                f"Trust level {min_level} required, current level: {trust_level}"
            )
        return user

    return _check


def require_active_user(user: User = Depends(get_current_user)) -> User:
    if user.status != "active":
        raise ForbiddenException(f"Account status is '{user.status}', must be 'active'")
    return user
