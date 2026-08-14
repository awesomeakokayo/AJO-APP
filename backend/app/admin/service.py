import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog, User, Verification
from app.core.exceptions import BadRequestException, NotFoundException
from app.users.models import SecurityEvent


async def assign_role(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role_name: str,
    reason: str,
    admin_id: uuid.UUID,
) -> None:
    """Grant a role (e.g. ``admin``) to a user with a full audit trail.

    Replaces the manual-SQL procedure: previously the ``admin`` role was
    seeded by a migration but there was no endpoint to assign it. Idempotent
    guard: assigning an already-held role is a 400 rather than a duplicate row.
    """
    from app.auth.dependencies import user_has_role
    from app.users.models import Role, UserRole

    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundException("User not found")
    if await user_has_role(session, user_id, role_name):
        raise BadRequestException(f"User already has the '{role_name}' role")

    role = (
        await session.execute(select(Role).where(Role.name == role_name))
    ).scalar_one_or_none()
    if role is None:
        role = Role(name=role_name, description=f"platform role: {role_name}")
        session.add(role)
        await session.flush()

    session.add(UserRole(user_id=user_id, role_id=role.id))
    session.add(
        AuditLog(
            user_id=user_id,
            action="admin.role_assigned",
            metadata_=json.dumps(
                {"role": role_name, "reason": reason, "admin_id": str(admin_id)}
            ),
        )
    )
    await session.flush()


async def revoke_role(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role_name: str,
    reason: str,
    admin_id: uuid.UUID,
) -> None:
    """Remove a role from a user with an audit trail."""
    from app.users.models import Role, UserRole

    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundException("User not found")

    row = (
        await session.execute(
            select(UserRole)
            .join(Role, UserRole.role_id == Role.id)
            .where(UserRole.user_id == user_id, Role.name == role_name)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BadRequestException(f"User does not have the '{role_name}' role")

    await session.delete(row)
    session.add(
        AuditLog(
            user_id=user_id,
            action="admin.role_revoked",
            metadata_=json.dumps(
                {"role": role_name, "reason": reason, "admin_id": str(admin_id)}
            ),
        )
    )
    await session.flush()


async def list_webhook_failures(session: AsyncSession, limit: int = 50) -> list[dict]:
    """Operator view of money-relevant webhook outcomes.

    Complements the payment.webhook_failed.v1 alert events with a queryable
    surface: every webhook that failed or was skipped because its reference
    could not be resolved, newest first.
    """
    from app.payments.constants import WEBHOOK_FAILED, WEBHOOK_SKIPPED
    from app.payments.models import WebhookEvent

    rows = (
        await session.execute(
            select(WebhookEvent)
            .where(WebhookEvent.processing_status.in_((WEBHOOK_FAILED, WEBHOOK_SKIPPED)))
            .order_by(WebhookEvent.received_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(e.id),
            "provider": e.provider,
            "event_type": e.event_type,
            "payment_reference": e.payment_reference,
            "processing_status": e.processing_status,
            "error_code": e.error_code,
            "received_at": str(e.received_at),
            "processed_at": str(e.processed_at) if e.processed_at else None,
        }
        for e in rows
    ]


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
