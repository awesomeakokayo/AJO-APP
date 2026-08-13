"""Payments test support: users, funded intents, stub providers."""

import uuid

import pytest

from app.auth.service import register
from app.db.base import async_session_factory
from app.payments.services.intents import create_payment_intent
from app.payments.services.attempts import initialize_payment_attempt, verify_payment_attempt


async def make_user(
    session,
    name: str = "PayUser",
    phone: str | None = None,
    email: str | None = None,
) -> "object":
    unique = uuid.uuid4().hex[:10]
    return await register(
        full_name=name,
        phone=phone or f"+23491{unique[:9]}",
        email=email or f"pay{unique}@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )


async def funded_intent(
    session, user, amount_minor: int = 20000, currency: str = "NGN", mode: str | None = None
):
    """Create, initialize and verify a console-funded intent (money lands in wallet)."""
    intent, _ = await create_payment_intent(
        session,
        user_id=user.id,
        amount_minor=amount_minor,
        currency=currency,
        purpose="wallet_funding",
        actor_user_id=user.id,
    )
    attempt, _ = await initialize_payment_attempt(
        session,
        intent_id=intent.id,
        user_id=user.id,
        provider="console",
        method_type="card",
        metadata={"mode": mode} if mode else None,
        actor_user_id=user.id,
    )
    await session.flush()
    await verify_payment_attempt(session, attempt_id=attempt.id, user_id=user.id)
    await session.commit()
    return intent, attempt


@pytest.fixture
async def clean_payments():
    from app.db.base import async_session_factory as _factory
    from sqlalchemy import text

    async def _clean():
        async with _factory() as session:
            await session.execute(
                text(
                    "TRUNCATE payment_audits, payment_reconciliations, refunds, webhook_events,"
                    " provider_transactions, payment_methods, payment_attempts, payment_intents"
                    " CASCADE"
                )
            )
            await session.commit()

    await _clean()
    yield _clean


@pytest.fixture(autouse=True)
async def _isolate_tables(clean_tables):
    await clean_tables()


@pytest.fixture
async def db():
    async with async_session_factory() as session:
        yield session
        await session.rollback()
        await session.close()
