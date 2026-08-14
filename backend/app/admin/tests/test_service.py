"""Admin service tests: verification queue, suspend/reinstate/ban, audit trail."""

import uuid

import pytest
from sqlalchemy import select

from app.admin.service import (
    ban_user,
    get_verification_queue,
    override_trust_level,
    reinstate_user,
    suspend_user,
)
from app.auth.models import AuditLog, User, Verification
from app.core.exceptions import BadRequestException, NotFoundException
from app.users.models import SecurityEvent, TrustEvent, TrustProfile

from .conftest import make_user


async def test_verification_queue_returns_only_pending(db, admin_user, member_user):
    db.add(
        Verification(
            user_id=member_user.id,
            verification_type="nin",
            status="pending",
        )
    )
    await db.flush()

    queue = await get_verification_queue(db)
    assert len(queue) == 1
    assert queue[0]["verification_id"] is not None
    assert queue[0]["verification_type"] == "nin"
    assert queue[0]["user_id"] == str(member_user.id)

    cleared_admin = await get_verification_queue(db)
    assert len(cleared_admin) == 1


async def test_suspend_user_marks_status_and_audits(db, admin_user):
    target = await make_user("SuspendTarget")
    await suspend_user(target.id, "fraud review", admin_user.id, db)
    await db.flush()

    user = await db.get(User, target.id)
    assert user.status == "suspended"

    audit = (
        await db.execute(
            select(AuditLog).where(AuditLog.user_id == target.id, AuditLog.action == "admin.user_suspended")
        )
    ).scalar_one()
    assert "fraud review" in audit.metadata_

    trust = (
        await db.execute(
            select(TrustEvent).where(
                TrustEvent.user_id == target.id, TrustEvent.event_type == "admin.user_suspended"
            )
        )
    ).scalar_one_or_none()
    assert trust is not None


async def test_suspend_unknown_user_raises_404(db, admin_user):
    with pytest.raises(NotFoundException):
        await suspend_user(uuid.uuid4(), "reason", admin_user.id, db)


async def test_cannot_suspend_banned_user(db, admin_user):
    target = await make_user("AlreadyBanned")
    banned = await db.get(User, target.id)
    banned.status = "banned"
    await db.flush()
    with pytest.raises(BadRequestException):
        await suspend_user(target.id, "reason", admin_user.id, db)


async def test_reinstate_requires_suspended(db, admin_user):
    target = await make_user("ReinstateMe")
    with pytest.raises(BadRequestException):
        await reinstate_user(target.id, "reason", admin_user.id, db)

    await suspend_user(target.id, "review", admin_user.id, db)
    await reinstate_user(target.id, "cleared", admin_user.id, db)
    await db.flush()

    user = await db.get(User, target.id)
    assert user.status == "active"

    audit = (
        await db.execute(
            select(AuditLog).where(AuditLog.user_id == target.id, AuditLog.action == "admin.user_reinstated")
        )
    ).scalar_one()
    assert "cleared" in audit.metadata_


async def test_ban_user_writes_security_event_and_audit(db, admin_user):
    target = await make_user("BanTarget")
    await ban_user(target.id, "policy violation", admin_user.id, db)
    await db.flush()

    user = await db.get(User, target.id)
    assert user.status == "banned"

    security = (
        await db.execute(
            select(SecurityEvent).where(
                SecurityEvent.user_id == target.id, SecurityEvent.event_type == "user_banned"
            )
        )
    ).scalar_one()
    assert security.triggered_step_up == "pending"

    audit = (
        await db.execute(
            select(AuditLog).where(AuditLog.user_id == target.id, AuditLog.action == "admin.user_banned")
        )
    ).scalar_one()
    assert audit is not None


async def test_trust_level_override_updates_profile_and_audits(db, admin_user):
    target = await make_user("OverrideTarget")
    await override_trust_level(target.id, new_level=3, reason="verified documents", admin_id=admin_user.id, session=db)
    await db.flush()

    profile = (await db.execute(select(TrustProfile).where(TrustProfile.user_id == target.id))).scalar_one()
    assert profile.trust_level == 3

    audit = (
        await db.execute(
            select(AuditLog).where(
                AuditLog.user_id == target.id, AuditLog.action == "admin.trust_level_override"
            )
        )
    ).scalar_one()
    assert str(admin_user.id) in audit.metadata_