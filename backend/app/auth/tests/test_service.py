import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog, Credential
from app.auth.service import register
from app.core.security import verify_pin
from app.db.base import async_session_factory
from app.users.models import TrustProfile


@pytest.fixture
async def session():
    async with async_session_factory() as s:
        yield s
        await s.rollback()
        await s.close()


@pytest.mark.asyncio
async def test_register_creates_user(session: AsyncSession):
    user = await register(
        full_name="Test User",
        phone="+2348012345678",
        email="test@example.com",
        pin="1234",
        ip_address="127.0.0.1",
        request_id=str(uuid.uuid4()),
        session=session,
    )
    assert user.full_name == "Test User"
    assert user.phone == "+2348012345678"
    assert user.email == "test@example.com"
    assert user.status == "pending_verification"


@pytest.mark.asyncio
async def test_register_creates_credential(session: AsyncSession):
    user = await register(
        full_name="Cred Test",
        phone="+2348012345679",
        email="cred@example.com",
        pin="5678",
        ip_address="127.0.0.1",
        request_id=str(uuid.uuid4()),
        session=session,
    )
    result = await session.execute(select(Credential).where(Credential.user_id == user.id))
    cred = result.scalar_one()
    assert cred.credential_type == "pin"
    assert verify_pin("5678", cred.hash)


@pytest.mark.asyncio
async def test_register_creates_trust_profile(session: AsyncSession):
    user = await register(
        full_name="Trust Test",
        phone="+2348012345680",
        email="trust@example.com",
        pin="1234",
        ip_address="127.0.0.1",
        request_id=str(uuid.uuid4()),
        session=session,
    )
    result = await session.execute(select(TrustProfile).where(TrustProfile.user_id == user.id))
    profile = result.scalar_one()
    assert profile.trust_level == 0


@pytest.mark.asyncio
async def test_register_creates_audit_log(session: AsyncSession):
    user = await register(
        full_name="Audit Test",
        phone="+2348012345681",
        email="audit@example.com",
        pin="1234",
        ip_address="127.0.0.1",
        request_id="test-req-123",
        session=session,
    )
    result = await session.execute(select(AuditLog).where(AuditLog.user_id == user.id))
    log = result.scalar_one()
    assert log.action == "user.registered"
    assert log.ip_address == "127.0.0.1"
    assert log.request_id == "test-req-123"


@pytest.mark.asyncio
async def test_register_phone_first_without_email(session: AsyncSession):
    """Phone-first onboarding: no email required at registration."""
    user = await register(
        full_name="Phone First",
        phone="+2348012345682",
        email=None,
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    assert user.email is None
    assert user.status == "pending_verification"

    # Only the phone Verification row is created (no email row to verify).
    from app.auth.models import Verification

    rows = (
        await session.execute(select(Verification).where(Verification.user_id == user.id))
    ).scalars().all()
    assert [r.verification_type for r in rows] == ["phone"]


@pytest.mark.asyncio
async def test_verify_phone_activates_without_email(session: AsyncSession):
    """A verified phone alone activates the account (email never blocks entry)."""
    from app.auth.service import verify_phone
    from app.core.redis_client import get_redis

    user = await register(
        full_name="Phone First Active",
        phone="+2348012345683",
        email=None,
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    await session.flush()

    r = await get_redis()
    otp = await r.get(f"otp:phone_verify:{user.id}")
    assert otp is not None

    result = await verify_phone(user.id, otp, session)
    assert result.status == "active"


@pytest.mark.asyncio
async def test_register_duplicate_phone_raises(session: AsyncSession):
    await register(
        full_name="First",
        phone="+2348000000000",
        email="first@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    from app.core.exceptions import ConflictException

    with pytest.raises(ConflictException):
        await register(
            full_name="Second",
            phone="+2348000000000",
            email="second@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
