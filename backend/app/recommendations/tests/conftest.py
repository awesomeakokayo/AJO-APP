"""Recommendation test support."""

import uuid
from datetime import datetime, timezone

import pytest

# Register all model tables in Base.metadata.
import app.circles.models  # noqa: F401
import app.contributions.models  # noqa: F401
import app.payments.models  # noqa: F401
import app.recommendations.models  # noqa: F401
import app.risk.models  # noqa: F401
import app.trust.models  # noqa: F401
import app.users.models  # noqa: F401
import app.wallet.models  # noqa: F401

from app.auth.service import register
from app.circles.constants import CIRCLE_STATUS_ACTIVE, PAYOUT_ORDER_ENTRY
from app.circles.models import Circle
from app.db.base import async_session_factory


async def make_user(session, name: str = "RecUser"):
    unique = uuid.uuid4().hex[:10]
    return await register(
        full_name=name,
        phone=f"+23480{unique[:10]}",
        email=f"rec{unique}@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )


async def make_circle(session, organizer, status: str = CIRCLE_STATUS_ACTIVE) -> Circle:
    now = datetime.now(timezone.utc)
    circle = Circle(
        name="Test Circle",
        status=status,
        organizer_id=organizer.id,
        currency="NGN",
        contribution_amount=20000.00,
        frequency="monthly",
        min_members=2,
        max_members=10,
        payout_order=PAYOUT_ORDER_ENTRY,
        rules_version=1,
        started_at=now,
        completed_at=now if status == "completed" else None,
    )
    session.add(circle)
    await session.flush()
    return circle


@pytest.fixture
async def db():
    async with async_session_factory() as session:
        yield session
        await session.rollback()
        await session.close()


@pytest.fixture(autouse=True)
async def _isolate(clean_tables):
    await clean_tables()
