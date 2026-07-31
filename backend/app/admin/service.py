import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog, User, Verification
from app.core.exceptions import BadRequestException, NotFoundException
from app.users.models import TrustEvent, TrustProfile


async def get_verification_queue(session: AsyncSession) -> list[dict]:
    result = await session.execute(
        select(User, Verification)
        .join(Verification, Verification.user_id == User.id)
        .where(Verification.status == "pending")
        .order_by(Verification.created_at)
    )
    rows = result.all()
    return [
        {
            "user_id": str(user.id),
            "full_name": user.full_name,
            "verification_id": str(ver.id),
            "verification_type": ver.verification_type,
            "created_at": str(ver.created_at),
        }
        for user, ver in rows
    ]


async def override_trust_level(
    user_id: uuid.UUID,
    new_level: int,
    reason: str,
    admin_id: uuid.UUID,
    session: AsyncSession,
) -> None:
    if new_level < 0 or new_level > 5:
        raise BadRequestException("Trust level must be between 0 and 5")

    result = await session.execute(select(TrustProfile).where(TrustProfile.user_id == user_id))
    profile = result.scalar_one_or_none()
    if not profile:
        raise NotFoundException("User trust profile not found")

    old_level = profile.trust_level
    profile.trust_level = new_level
    profile.last_recalculated_at = datetime.now(timezone.utc)

    direction = "increase" if new_level > old_level else "decrease"
    trust_event = TrustEvent(
        user_id=user_id,
        event_type="admin_override",
        direction=direction,
        weight=abs(new_level - old_level),
        reason=reason,
    )
    session.add(trust_event)

    audit = AuditLog(
        user_id=user_id,
        action="admin.trust_level_override",
        metadata_=json.dumps({
            "old_level": old_level,
            "new_level": new_level,
            "reason": reason,
            "admin_id": str(admin_id),
        }),
    )
    session.add(audit)
    await session.flush()


async def suspend_user(
    user_id: uuid.UUID,
    reason: str,
    admin_id: uuid.UUID,
    session: AsyncSession,
) -> None:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    if user.status == "banned":
        raise BadRequestException("Cannot suspend a banned user")

    user.status = "suspended"
    user.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=user_id,
        action="admin.user_suspended",
        metadata_=json.dumps({"reason": reason, "admin_id": str(admin_id)}),
    )
    session.add(audit)
    await session.flush()


async def reinstate_user(
    user_id: uuid.UUID,
    reason: str,
    admin_id: uuid.UUID,
    session: AsyncSession,
) -> None:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    if user.status != "suspended":
        raise BadRequestException("User is not suspended")

    user.status = "active"
    user.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=user_id,
        action="admin.user_reinstated",
        metadata_=json.dumps({"reason": reason, "admin_id": str(admin_id)}),
    )
    session.add(audit)
    await session.flush()


async def ban_user(
    user_id: uuid.UUID,
    reason: str,
    admin_id: uuid.UUID,
    session: AsyncSession,
) -> None:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    user.status = "banned"
    user.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=user_id,
        action="admin.user_banned",
        metadata_=json.dumps({"reason": reason, "admin_id": str(admin_id)}),
    )
    session.add(audit)
    await session.flush()
