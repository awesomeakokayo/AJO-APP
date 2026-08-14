"""Email OTP delivery: registration dispatches it, verification redeems it."""

import uuid

import pytest
from sqlalchemy import select

from app.auth.models import AuditLog, User, Verification
from app.auth.service import register, resend_otp, verify_email
from app.core.exceptions import BadRequestException
from app.core.redis_client import get_redis
from app.db.base import async_session_factory


async def _make_user(*, email_verified: bool = False, phone_verified: bool = False):
    async with async_session_factory() as session:
        user = await register(
            full_name="Email OTP Test",
            phone=f"+23474{uuid.uuid4().hex[:9]}",
            email=f"emailotp-{uuid.uuid4().hex[:10]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        if email_verified:
            user.email_verified_at = None
        if phone_verified:
            from datetime import datetime, timezone

            user.phone_verified_at = datetime.now(timezone.utc)
        await session.commit()
        return user


@pytest.mark.asyncio
async def test_register_stores_both_otps():
    user = await _make_user()
    r = await get_redis()

    phone_otp = await r.get(f"otp:phone_verify:{user.id}")
    email_otp = await r.get(f"otp:email_verify:{user.id}")
    assert phone_otp, "phone OTP must be stored"
    assert email_otp, "email OTP must be stored"
    assert len(phone_otp) == 6
    assert len(email_otp) == 6


@pytest.mark.asyncio
async def test_verify_email_end_to_end():
    user = await _make_user()
    r = await get_redis()
    otp = await r.get(f"otp:email_verify:{user.id}")
    assert otp is not None

    async with async_session_factory() as session:
        result = await verify_email(user.id, otp, session)
        await session.commit()
    assert result.id == user.id

    async with async_session_factory() as session:
        user = await session.get(User, user.id)
        assert user.email_verified_at is not None
        assert user.status != "active"  # phone not yet verified

        verification = (
            await session.execute(
                select(Verification).where(
                    Verification.user_id == user.id,
                    Verification.verification_type == "email",
                )
            )
        ).scalar_one()
        assert verification.status == "verified"

        audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.user_id == user.id, AuditLog.action == "user.email_verified"
                )
            )
        ).scalar_one()
        assert audit is not None

        # OTP is single-use: consumed on verification
        r = await get_redis()
        assert await r.get(f"otp:email_verify:{user.id}") is None


@pytest.mark.asyncio
async def test_verify_email_activates_when_phone_verified():
    user = await _make_user(phone_verified=True)
    r = await get_redis()
    otp = await r.get(f"otp:email_verify:{user.id}")

    async with async_session_factory() as session:
        await verify_email(user.id, otp, session)
        await session.commit()

    async with async_session_factory() as session:
        user = await session.get(User, user.id)
        assert user.status == "active"


@pytest.mark.asyncio
async def test_verify_email_wrong_otp_raises():
    user = await _make_user()
    async with async_session_factory() as session:
        with pytest.raises(BadRequestException):
            await verify_email(user.id, "000000", session)


@pytest.mark.asyncio
async def test_resend_email_otp_fresh_token():
    user = await _make_user()
    r = await get_redis()
    original = await r.get(f"otp:email_verify:{user.id}")

    async with async_session_factory() as session:
        await resend_otp(user.id, "email", session)
        await session.commit()

    refreshed = await r.get(f"otp:email_verify:{user.id}")
    assert refreshed is not None
    assert refreshed != original