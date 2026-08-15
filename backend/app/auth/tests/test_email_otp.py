"""Email OTP delivery: registration dispatches it, verification redeems it."""

import uuid

import pytest
from sqlalchemy import select

from app.auth.models import AuditLog, User, Verification
from app.auth.service import add_email, register, resend_otp, verify_email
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
async def test_phone_first_register_dispatches_only_phone_otp():
    """Registration without email stores only the phone OTP (no email OTP)."""
    async with async_session_factory() as session:
        user = await register(
            full_name="Phone First OTP",
            phone=f"+23472{uuid.uuid4().hex[:9]}",
            email=None,
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        user_id = user.id

    r = await get_redis()
    assert await r.get(f"otp:phone_verify:{user_id}"), "phone OTP must be stored"
    assert await r.get(f"otp:email_verify:{user_id}") is None, "no email OTP expected"


@pytest.mark.asyncio
async def test_add_email_sends_otp_and_verifies():
    """Phone-first user adds an email from Settings; OTP verify completes it."""
    async with async_session_factory() as session:
        user = await register(
            full_name="Add Email User",
            phone=f"+23471{uuid.uuid4().hex[:9]}",
            email=None,
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        user_id = user.id

    new_email = f"added-{uuid.uuid4().hex[:10]}@example.com"
    async with async_session_factory() as session:
        user = await add_email(user_id, new_email, session)
        await session.commit()
    assert user.email == new_email

    r = await get_redis()
    otp = await r.get(f"otp:email_verify:{user_id}")
    assert otp, "email OTP must be stored after add_email"

    async with async_session_factory() as session:
        result = await verify_email(user_id, otp, session)
        await session.commit()
    assert result.id == user_id

    async with async_session_factory() as session:
        user = await session.get(User, user_id)
        assert user.email == new_email
        assert user.email_verified_at is not None

        verification = (
            await session.execute(
                select(Verification).where(
                    Verification.user_id == user_id,
                    Verification.verification_type == "email",
                )
            )
        ).scalar_one()
        assert verification.status == "verified"

        audit = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.user_id == user_id, AuditLog.action == "user.email_added"
                )
            )
        ).scalar_one()
        assert audit is not None


@pytest.mark.asyncio
async def test_add_email_conflict_raises():
    async with async_session_factory() as session:
        first = await register(
            full_name="Email Owner",
            phone=f"+23470{uuid.uuid4().hex[:9]}",
            email=f"owner-{uuid.uuid4().hex[:10]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        claimed = first.email

    async with async_session_factory() as session:
        second = await register(
            full_name="Claimer",
            phone=f"+23469{uuid.uuid4().hex[:9]}",
            email=None,
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        second_id = second.id

    from app.core.exceptions import ConflictException

    async with async_session_factory() as session:
        with pytest.raises(ConflictException):
            await add_email(second_id, claimed, session)


@pytest.mark.asyncio
async def test_add_email_already_verified_raises():
    async with async_session_factory() as session:
        user = await register(
            full_name="Verified Owner",
            phone=f"+23468{uuid.uuid4().hex[:9]}",
            email=f"vowner-{uuid.uuid4().hex[:10]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        user_id, email = user.id, user.email

    r = await get_redis()
    otp = await r.get(f"otp:email_verify:{user_id}")
    async with async_session_factory() as session:
        await verify_email(user_id, otp, session)
        await session.commit()

    from app.core.exceptions import BadRequestException

    async with async_session_factory() as session:
        with pytest.raises(BadRequestException):
            await add_email(user_id, email, session)


@pytest.mark.asyncio
async def test_resend_email_otp_without_email_raises():
    async with async_session_factory() as session:
        user = await register(
            full_name="No Email User",
            phone=f"+23467{uuid.uuid4().hex[:9]}",
            email=None,
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        user_id = user.id

    from app.core.exceptions import BadRequestException

    async with async_session_factory() as session:
        with pytest.raises(BadRequestException):
            await resend_otp(user_id, "email", session)


@pytest.mark.asyncio
async def test_add_email_endpoint_requires_active_user_and_returns_otp_sent():
    """POST /auth/email is authenticated and dispatches an OTP."""
    import httpx
    from fastapi import FastAPI, HTTPException

    from app.auth.dependencies import require_active_user
    from app.auth.router import router as auth_router

    async with async_session_factory() as session:
        user = await register(
            full_name="Endpoint User",
            phone=f"+23466{uuid.uuid4().hex[:9]}",
            email=None,
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        user_id = user.id

    app = FastAPI()
    app.include_router(auth_router)

    async def _override_user():
        async with async_session_factory() as s:
            u = await s.get(User, user_id)
        if u is None:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return u

    app.dependency_overrides[require_active_user] = _override_user

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        new_email = f"endpoint-{uuid.uuid4().hex[:10]}@example.com"
        resp = await client.post(
            "/auth/email", json={"email": new_email.upper()}
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["email"] == new_email
        assert resp.json()["message"] == "OTP sent to email"

    r = await get_redis()
    assert await r.get(f"otp:email_verify:{user_id}") is not None

    async with async_session_factory() as session:
        user = await session.get(User, user_id)
        assert user.email == new_email  # normalized to lowercase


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