"""Admin test support: users, the admin role grant, and a router client."""

import uuid

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from app.admin.router import router as admin_router
from app.auth.dependencies import get_current_user
from app.auth.service import register
from app.db.base import async_session_factory
from app.users.models import Role, UserRole

_ACTIVE: dict = {"user": None}


async def make_user(name: str, status: str = "active"):
    async with async_session_factory() as session:
        user = await register(
            full_name=name,
            phone=f"+23495{uuid.uuid4().hex[:9]}",
            email=f"admin-{name.lower()}-{uuid.uuid4().hex[:8]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        user.status = status
        await session.commit()
        return user


async def make_admin(name: str = "RootAdmin"):
    user = await make_user(name)
    async with async_session_factory() as session:
        role = (
            await session.execute(select(Role).where(Role.name == "admin"))
        ).scalar_one_or_none()
        if role is None:
            role = Role(name="admin", description="platform administrator")
            session.add(role)
            await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role.id))
        await session.commit()
    return user


async def _unique_phone() -> str:
    return f"+23496{uuid.uuid4().hex[:9]}"


async def _unique_email(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
async def db():
    async with async_session_factory() as session:
        yield session
        await session.rollback()
        await session.close()


@pytest.fixture(autouse=True)
async def _isolate_tables(clean_tables):
    await clean_tables()


@pytest.fixture
async def admin_user():
    return await make_admin()


@pytest.fixture
async def member_user():
    return await make_user("Member")


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(admin_router)

    async def _override_user():
        if _ACTIVE["user"] is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=401, detail="Not authenticated")
        return _ACTIVE["user"]

    app.dependency_overrides[get_current_user] = _override_user
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def authenticated_admin(admin_user):
    _ACTIVE["user"] = admin_user
    return admin_user


@pytest.fixture
async def authenticated_member(member_user):
    _ACTIVE["user"] = member_user
    return member_user