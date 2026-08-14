"""Users test support: committed users and a router client."""

import uuid

import httpx
import pytest
from fastapi import FastAPI

from app.auth.dependencies import get_current_user
from app.auth.service import register
from app.db.base import async_session_factory
from app.users.router import router as users_router

_ACTIVE: dict = {"user": None}


async def make_user(name: str):
    async with async_session_factory() as session:
        user = await register(
            full_name=name,
            phone=f"+23497{uuid.uuid4().hex[:9]}",
            email=f"user-{name.lower()}-{uuid.uuid4().hex[:8]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        user.status = "active"
        await session.commit()
        return user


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
async def me():
    return await make_user("ProfileUser")


@pytest.fixture
async def client():
    app = FastAPI()
    app.include_router(users_router)

    async def _override_user():
        if _ACTIVE["user"] is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=401, detail="Not authenticated")
        return _ACTIVE["user"]

    app.dependency_overrides[get_current_user] = _override_user
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def authenticated_me(me):
    _ACTIVE["user"] = me
    return me