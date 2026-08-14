from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.security import decode_token
from app.db.base import get_session
from app.users.models import Role, TrustProfile, UserRole

ADMIN_ROLE_NAME = "admin"


async def user_has_role(session: AsyncSession, user_id, role_name: str) -> bool:
    """True when the user holds ``role_name`` in the roles table."""
    result = await session.execute(
        select(UserRole.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == user_id, Role.name == role_name)
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def list_user_roles(session: AsyncSession, user_id) -> list[str]:
    result = await session.execute(
        select(Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
        .order_by(Role.name)
    )
    return list(result.scalars().all())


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


async def require_admin_role(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    """Reject callers that do not hold the ``admin`` role (403).

    Authority is always re-checked against the database: the roles claim in the
    JWT is informational only and must never be trusted on its own.
    """
    if not await user_has_role(session, user.id, ADMIN_ROLE_NAME):
        raise ForbiddenException("Admin privileges required")
    return user


async def get_user_trust_level_value(user_id, session: AsyncSession) -> int:
    result = await session.execute(
        select(TrustProfile.trust_level).where(TrustProfile.user_id == user_id)
    )
    level = result.scalar_one_or_none()
    return level if level is not None else 0


def require_trust_level(min_level: int):
    async def _check(
        user: User = Depends(get_current_user),
        session: AsyncSession = Depends(get_session),
    ) -> User:
        trust_level = await get_user_trust_level_value(user.id, session)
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
