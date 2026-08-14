"""PIN reset flow: OTP is keyed by the identifier, confirm redeems it."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.auth.models import AuditLog, Credential, Device, RefreshToken, User
from app.auth.service import confirm_pin_reset, register, request_pin_reset
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.core.redis_client import get_redis
from app.core.security import verify_pin
from app.db.base import async_session_factory
from app.users.models import SecurityEvent


async def _make_user():
    async with async_session_factory() as session:
        user = await register(
            full_name="Pin Reset Test",
            phone=f"+23473{uuid.uuid4().hex[:9]}",
            email=f"pinreset-{uuid.uuid4().hex[:10]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        return user


@pytest.mark.asyncio
async def test_pin_reset_round_trip_by_email():
    user = await _make_user()
    identifier = user.email

    async with async_session_factory() as session:
        await request_pin_reset(identifier, session)
        await session.commit()

    r = await get_redis()
    otp = await r.get(f"pin_reset:{identifier}")
    assert otp is not None, "OTP must be stored under the identifier key"

    async with async_session_factory() as session:
        await confirm_pin_reset(identifier, otp, "9999", session)
        await session.commit()

    async with async_session_factory() as session:
        cred = (
            await session.execute(
                select(Credential).where(
                    Credential.user_id == user.id, Credential.credential_type == "pin"
                )
            )
        ).scalar_one()
        assert verify_pin("9999", cred.hash)
        assert not verify_pin("1234", cred.hash)


@pytest.mark.asyncio
async def test_pin_reset_by_phone_identifier():
    user = await _make_user()

    async with async_session_factory() as session:
        await request_pin_reset(user.phone, session)
        await session.commit()

    r = await get_redis()
    otp = await r.get(f"pin_reset:{user.phone}")
    assert otp is not None

    async with async_session_factory() as session:
        result = await confirm_pin_reset(user.phone, otp, "2468", session)
        await session.commit()
    assert result.id == user.id


@pytest.mark.asyncio
async def test_pin_reset_wrong_otp_raises():
    user = await _make_user()

    async with async_session_factory() as session:
        await request_pin_reset(user.phone, session)
        await session.commit()

    async with async_session_factory() as session:
        with pytest.raises(BadRequestException):
            await confirm_pin_reset(user.phone, "000000", "9999", session)


@pytest.mark.asyncio
async def test_pin_reset_unknown_user_raises():
    identifier = f"ghost-{uuid.uuid4().hex[:8]}@example.com"
    r = await get_redis()
    await r.setex(f"pin_reset:{identifier}", 300, "123456")

    async with async_session_factory() as session:
        with pytest.raises(NotFoundException):
            await confirm_pin_reset(identifier, "123456", "9999", session)


@pytest.mark.asyncio
async def test_pin_reset_revokes_sessions_and_audits():
    user = await _make_user()

    async with async_session_factory() as session:
        now = datetime.now(timezone.utc)
        session.add(
            RefreshToken(
                user_id=user.id,
                token_hash=uuid.uuid4().hex,
                family_id=uuid.uuid4(),
                expires_at=now + timedelta(days=1),
                status="active",
            )
        )
        session.add(
            Device(
                user_id=user.id,
                device_fingerprint="fp-pin-reset",
                status="pending_trust",
            )
        )
        await session.commit()

    async with async_session_factory() as session:
        await request_pin_reset(user.phone, session)
        await session.commit()
    r = await get_redis()
    otp = await r.get(f"pin_reset:{user.phone}")

    async with async_session_factory() as session:
        await confirm_pin_reset(user.phone, otp, "1357", session)
        await session.commit()

    async with async_session_factory() as session:
        token = (
            await session.execute(
                select(RefreshToken).where(RefreshToken.user_id == user.id)
            )
        ).scalar_one()
        assert token.status == "revoked"

        device = (
            await session.execute(select(Device).where(Device.user_id == user.id))
        ).scalar_one()
        assert device.status == "revoked"

        event = (
            await session.execute(
                select(SecurityEvent).where(
                    SecurityEvent.user_id == user.id,
                    SecurityEvent.event_type == "pin_reset",
                )
            )
        ).scalar_one()
        assert event.triggered_step_up == "pending"

        audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.user_id == user.id, AuditLog.action == "user.pin_reset"
                )
            )
        ).scalar_one()
        assert audit is not None


@pytest.mark.asyncio
async def test_pin_reset_unknown_identifier_never_dispatches():
    """M5: an unknown identifier must not produce an OTP (no enumeration/bombing)."""
    identifier = f"ghost-{uuid.uuid4().hex[:8]}@example.com"

    async with async_session_factory() as session:
        await request_pin_reset(identifier, session)
        await session.commit()

    r = await get_redis()
    assert await r.get(f"pin_reset:{identifier}") is None


@pytest.mark.asyncio
async def test_pin_reset_banned_user_never_dispatches_or_confirms():
    """M5: banned/deactivated accounts get no OTP and cannot confirm a reset."""
    user = await _make_user()

    async with async_session_factory() as session:
        db_user = await session.get(User, user.id)
        db_user.status = "banned"
        await session.commit()

    async with async_session_factory() as session:
        await request_pin_reset(user.phone, session)
        await session.commit()

    r = await get_redis()
    assert await r.get(f"pin_reset:{user.phone}") is None

    # Even if an OTP somehow existed, confirm must reject the banned account.
    await r.set(f"pin_reset:{user.phone}", "123456", ex=300)
    async with async_session_factory() as session:
        with pytest.raises(ForbiddenException):
            await confirm_pin_reset(user.phone, "123456", "9999", session)