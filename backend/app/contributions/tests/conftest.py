"""Contribution test support: users, active circles, plans, wallets."""

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.auth.service import register
from app.circles.constants import (
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_ROLE_MEMBER,
    MEMBERSHIP_ROLE_ORGANIZER,
    PAYOUT_ORDER_ENTRY,
)
from app.circles.models import Circle, CircleMembership
from app.contributions import repository
from app.contributions.service import activate_contribution_plan
from app.db.base import async_session_factory
from app.wallet.service import create_wallet


async def make_user(
    session,
    name: str = "ContribUser",
    phone: str | None = None,
    email: str | None = None,
):
    unique = uuid.uuid4().hex[:10]
    return await register(
        full_name=name,
        phone=phone or f"+23480{unique[:10]}",
        email=email or f"contrib{unique}@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )


async def make_plan(
    session,
    users,
    amount: Decimal = Decimal("20000.00"),
    frequency: str = "weekly",
    started_at: datetime | None = None,
) -> tuple[Circle, list[CircleMembership]]:
    """Build an active circle + memberships + activated contribution plan."""
    now = datetime.now(timezone.utc)
    circle = Circle(
        name="Contrib Rosca",
        status="active",
        organizer_id=users[0].id,
        currency="NGN",
        contribution_amount=amount,
        frequency=frequency,
        min_members=2,
        max_members=len(users) + 10,
        payout_order=PAYOUT_ORDER_ENTRY,
        rules_version=1,
        started_at=started_at or now,
    )
    session.add(circle)
    await session.flush()

    memberships = []
    for i, user in enumerate(users):
        membership = CircleMembership(
            circle_id=circle.id,
            user_id=user.id,
            role=MEMBERSHIP_ROLE_ORGANIZER if i == 0 else MEMBERSHIP_ROLE_MEMBER,
            status=MEMBERSHIP_ACTIVE,
            joined_at=now + timedelta(seconds=i),
        )
        session.add(membership)
        memberships.append(membership)
    await session.flush()

    for user in users:
        await create_wallet(session, user.id)

    await activate_contribution_plan(session, circle)
    await session.flush()
    return circle, memberships


async def pay_obligation(
    session, obligation, user_id, amount_minor: int | None = None, event_id: str | None = None
):
    """Create the contribution payment intent, fund the member's wallet as the
    payments bridge would, then confirm a payment (which encumbers the funds)."""
    from app.contributions.service import apply_succeeded_payment, create_obligation_payment_intent
    from app.wallet.service import credit_wallet

    intent, _ = await create_obligation_payment_intent(
        session, obligation_id=obligation.id, user_id=user_id
    )
    await session.flush()
    event_id = event_id or str(uuid.uuid4())
    await credit_wallet(
        session,
        user_id=user_id,
        amount_kobo=amount_minor or obligation.amount_minor,
        currency=obligation.currency,
        reference_type="payment_intent",
        reference_id=intent.id,
        description="Test wallet funding",
        correlation_id=event_id,
        idempotency_key=f"payment:{intent.id}:fund",
        created_by=user_id,
    )
    await session.flush()
    return await apply_succeeded_payment(
        session,
        event_id=event_id,
        payment_intent_id=intent.id,
        amount_minor=amount_minor or obligation.amount_minor,
        currency=obligation.currency,
    )


async def pay_all_cycle(session, cycle, memberships):
    """Pay every obligation of a cycle whose owner is in ``memberships``."""
    obligations = await repository.list_cycle_obligations(session, cycle.id)
    by_membership = {m.id: m for m in memberships}
    for obligation in obligations:
        member = by_membership.get(obligation.membership_id)
        if member is None:
            continue
        await pay_obligation(session, obligation, member.user_id)
    await session.flush()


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
async def members():
    async with async_session_factory() as session:
        users = [await make_user(session, f"Member{i}") for i in range(3)]
        await session.commit()
        yield users
        await session.rollback()
        await session.close()
