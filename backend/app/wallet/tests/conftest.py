"""Shared fixtures for wallet tests (live PostgreSQL session per test)."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.service import register
from app.db.base import async_session_factory


@pytest.fixture
async def session():
    async with async_session_factory() as s:
        yield s
        await s.rollback()
        await s.close()


@pytest.fixture
async def wallet_user(session: AsyncSession):
    """A freshly registered user whose wallet can be created on demand."""
    user = await register(
        full_name="Wallet Tester",
        phone=f"+23470{uuid.uuid4().hex[:9]}",
        email=f"wallet{uuid.uuid4().hex[:8]}@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    await session.commit()
    return user


@pytest.fixture
async def wallet_pair(session: AsyncSession):
    """Two independent users for transfer tests."""

    async def _make(name: str) -> object:
        user = await register(
            full_name=name,
            phone=f"+23481{uuid.uuid4().hex[:9]}",
            email=f"{name}{uuid.uuid4().hex[:8]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        return user

    return {"source": await _make("Source User"), "dest": await _make("Dest User")}
