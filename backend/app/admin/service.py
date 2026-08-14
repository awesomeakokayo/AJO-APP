import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog, User, Verification
from app.core.exceptions import BadRequestException, NotFoundException
from app.users.models import SecurityEvent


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
    """Delegate to the trust service, the single authority over trust scores."""
    from app.trust.service import apply_admin_override

    await apply_admin_override(
        user_id=user_id,
        target_level=new_level,
        reason=reason,
        admin_id=admin_id,
        session=session,
    )
    session.add(
        AuditLog(
            user_id=user_id,
            action="admin.trust_level_override",
            metadata_=json.dumps(
                {"new_level": new_level, "reason": reason, "admin_id": str(admin_id)}
            ),
        )
    )
    await session.flush()


def _write_security_event(user_id, event_type, reason) -> SecurityEvent:
    """Construct a SecurityEvent row (pure factory, no I/O — must stay sync)."""
    return SecurityEvent(
        user_id=user_id,
        event_type=event_type,
        triggered_step_up="pending",
        created_at=datetime.now(timezone.utc),
    )


async def _record_trust_event(session, event_type, user_id, reason, related=None):
    from app.trust.publish import record_and_enqueue

    await record_and_enqueue(
        session,
        event_type,
        user_id=user_id,
        actor="admin",
        source="admin_service",
        reason=reason,
        related_entity_ref=related,
    )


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

    session.add(
        AuditLog(
            user_id=user_id,
            action="admin.user_suspended",
            metadata_=json.dumps({"reason": reason, "admin_id": str(admin_id)}),
        )
    )
    await _record_trust_event(session, "admin.user_suspended", user_id, reason)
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

    session.add(
        AuditLog(
            user_id=user_id,
            action="admin.user_reinstated",
            metadata_=json.dumps({"reason": reason, "admin_id": str(admin_id)}),
        )
    )
    await _record_trust_event(session, "admin.user_reinstated", user_id, reason)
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

    session.add(_write_security_event(user_id, "user_banned", reason))
    session.add(
        AuditLog(
            user_id=user_id,
            action="admin.user_banned",
            metadata_=json.dumps({"reason": reason, "admin_id": str(admin_id)}),
        )
    )
    # Terminal state: no trust recalculation is enqueued for bans.
    await session.flush()
