"""Payment intent tests: creation, idempotency, ownership, cancel, expiry."""

import pytest
from sqlalchemy import select, text

from app.payments.exceptions import (
    DuplicatePaymentReference,
    IllegalPaymentTransition,
    PaymentIdempotencyConflict,
    PaymentIntentNotFound,
    PaymentInvalidState,
)
from app.payments.services.intents import (
    cancel_payment_intent,
    create_payment_intent,
    expire_due_intents,
    expire_payment_intent,
    get_payment_intent_for_user,
)
from app.trust.models import OutboxEvent
from app.wallet.repository import get_default_wallet
from app.payments.tests.conftest import make_user


async def test_create_intent_wallet_funding_materializes_wallet_and_events(db):
    user = await make_user(db)
    intent, created = await create_payment_intent(
        db,
        user_id=user.id,
        amount_minor=50000,
        currency="NGN",
        purpose="wallet_funding",
        actor_user_id=user.id,
    )
    await db.commit()

    assert created is True
    assert intent.status == "created"
    assert intent.amount_minor == 50000
    assert intent.currency == "NGN"
    assert intent.provider is None
    assert intent.wallet_id is not None

    wallet = await get_default_wallet(db, user.id, "NGN")
    assert wallet is not None and wallet.id == intent.wallet_id

    events = (
        (
            await db.execute(
                select(OutboxEvent).where(OutboxEvent.event_type == "payment.intent_created.v1")
            )
        )
        .scalars()
        .all()
    )
    assert len(events) == 1
    assert events[0].payload.get("amount") == 50000


async def test_create_intent_exact_replay_returns_existing(db):
    user = await make_user(db)
    key = "idem-create-exact"
    first, created = await create_payment_intent(
        db,
        user_id=user.id,
        amount_minor=3000,
        currency="NGN",
        purpose="wallet_funding",
        idempotency_key=key,
    )
    await db.commit()
    second, created_again = await create_payment_intent(
        db,
        user_id=user.id,
        amount_minor=3000,
        currency="NGN",
        purpose="wallet_funding",
        idempotency_key=key,
    )
    assert created_again is False
    assert second.id == first.id


async def test_create_intent_same_key_different_amount_conflicts(db):
    user = await make_user(db)
    await create_payment_intent(
        db,
        user_id=user.id,
        amount_minor=3000,
        currency="NGN",
        purpose="wallet_funding",
        idempotency_key="idem-conflict",
    )
    await db.commit()
    with pytest.raises(PaymentIdempotencyConflict):
        await create_payment_intent(
            db,
            user_id=user.id,
            amount_minor=9999,
            currency="NGN",
            purpose="wallet_funding",
            idempotency_key="idem-conflict",
        )


async def test_create_intent_duplicate_custom_reference_rejected(db):
    user = await make_user(db)
    await create_payment_intent(
        db,
        user_id=user.id,
        amount_minor=100,
        currency="NGN",
        purpose="other",
        reference="dup-ref-x",
    )
    await db.commit()
    with pytest.raises(DuplicatePaymentReference):
        await create_payment_intent(
            db,
            user_id=user.id,
            amount_minor=100,
            currency="NGN",
            purpose="other",
            reference="dup-ref-x",
        )


@pytest.mark.parametrize(
    "amount",
    [0, -5, 10_000_000_001],
)
async def test_create_intent_rejects_invalid_amounts(db, amount):
    user = await make_user(db)
    with pytest.raises(PaymentInvalidState):
        await create_payment_intent(
            db, user_id=user.id, amount_minor=amount, currency="NGN", purpose="other"
        )


async def test_create_intent_rejects_invalid_currency_and_purpose(db):
    user = await make_user(db)
    with pytest.raises(PaymentInvalidState):
        await create_payment_intent(
            db, user_id=user.id, amount_minor=100, currency="ngn", purpose="other"
        )
    with pytest.raises(PaymentInvalidState):
        await create_payment_intent(
            db, user_id=user.id, amount_minor=100, currency="NGN", purpose="hack"
        )


async def test_ownership_scoped_reads(db):
    owner = await make_user(db, "Owner")
    stranger = await make_user(db, "Stranger", phone="+2349199999991", email="stranger@example.com")
    intent, _ = await create_payment_intent(
        db, user_id=owner.id, amount_minor=100, currency="NGN", purpose="other"
    )
    await db.commit()

    got = await get_payment_intent_for_user(db, intent.id, owner.id)
    assert got.id == intent.id

    with pytest.raises(PaymentIntentNotFound):
        await get_payment_intent_for_user(db, intent.id, stranger.id)


async def test_cancel_intent_then_recancel_forbidden(db):
    user = await make_user(db)
    intent, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=100, currency="NGN", purpose="other"
    )
    await db.commit()
    cancelled = await cancel_payment_intent(
        db, intent_id=intent.id, user_id=user.id, actor_user_id=user.id
    )
    assert cancelled.status == "cancelled"
    with pytest.raises(IllegalPaymentTransition):
        await cancel_payment_intent(db, intent_id=intent.id, user_id=user.id)


async def test_expire_due_intents_skips_fresh_and_marks_old(db):
    user = await make_user(db)
    fresh, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=100, currency="NGN", purpose="other"
    )
    old, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=200, currency="NGN", purpose="other"
    )
    await db.commit()

    await db.execute(
        text("UPDATE payment_intents SET expires_at = NOW() - INTERVAL '1 hour' WHERE id = :id"),
        {"id": old.id},
    )
    await db.commit()

    expired = await expire_due_intents(db)
    expired_ids = {e.id for e in expired}
    assert old.id in expired_ids
    assert fresh.id not in expired_ids

    await db.commit()
    from app.payments import repository

    assert (await repository.get_payment_intent(db, old.id)).status == "expired"
    assert (await repository.get_payment_intent(db, fresh.id)).status == "created"


async def test_expire_payment_intent_respects_ttl(db):
    user = await make_user(db)
    intent, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=100, currency="NGN", purpose="other"
    )
    await db.commit()
    result = await expire_payment_intent(db, intent_id=intent.id)
    assert result.status == "created"  # not yet due

    await db.execute(
        text("UPDATE payment_intents SET expires_at = NOW() - INTERVAL '1 hour' WHERE id = :id"),
        {"id": intent.id},
    )
    await db.commit()
    result = await expire_payment_intent(db, intent_id=intent.id)
    assert result.status == "expired"
