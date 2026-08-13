"""Risk test support: users, circles + organizer fixtures."""

import uuid
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa

# Register all model tables in Base.metadata. The risk engine reads
# contributions/penalties/payouts whose FKs reference payment_intents, which
# is only registered if app.payments.models is imported. Mirrors how the
# contributions tests import app.contributions.service for the same reason.
import app.contributions.models  # noqa: F401
import app.circles.models  # noqa: F401
import app.payments.models  # noqa: F401
import app.wallet.models  # noqa: F401

from app.auth.service import register
from app.circles.constants import (
    PAYOUT_ORDER_ENTRY,
)
from app.circles.models import Circle
from app.db.base import async_session_factory


async def make_user(session, name: str = "RiskUser"):
    unique = uuid.uuid4().hex[:10]
    return await register(
        full_name=name,
        phone=f"+23480{unique[:10]}",
        email=f"risk{unique}@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )


async def make_trust_profile(session, user_id, overall_trust_index: float = 4.0):
    """Seed a TrustProfile so the organizer-trust signal is exercised."""
    from app.users.models import TrustProfile

    existing = (
        (await session.execute(sa.select(TrustProfile).where(TrustProfile.user_id == user_id)))
        .scalars()
        .first()
    )
    if existing is None:
        profile = TrustProfile(
            user_id=user_id,
            overall_trust_index=overall_trust_index,
            trust_level=3,
            last_recalculated_at=datetime.now(timezone.utc),
        )
        session.add(profile)
    else:
        existing.overall_trust_index = overall_trust_index
        existing.trust_level = 3
        existing.last_recalculated_at = datetime.now(timezone.utc)
        profile = existing
    await session.flush()
    return profile


async def make_circle(session, organizer, status: str = "active") -> Circle:
    now = datetime.now(timezone.utc)
    circle = Circle(
        name="Risk Rosca",
        status=status,
        organizer_id=organizer.id,
        currency="NGN",
        contribution_amount=20000.00,
        frequency="weekly",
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
