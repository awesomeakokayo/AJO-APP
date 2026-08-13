"""Payment attempt tests: initialize, verify, success finalization, mismatch,
timeout (spec §60-61) and replay absorption."""

import pytest
from sqlalchemy import select

from app.payments import repository
from app.payments.exceptions import (
    PaymentAttemptNotFound,
    PaymentInvalidState,
    ProviderAmountMismatch,
    ProviderConfigurationError,
    ProviderUnavailable,
)
from app.payments.models import ProviderTransaction
from app.payments.providers.base import (
    ProviderTransactionState,
    ProviderVerification,
)
from app.payments.services.attempts import (
    finalize_successful_payment,
    initialize_payment_attempt,
    verify_payment_attempt,
)
from app.payments.services.intents import create_payment_intent
from app.wallet.models import Transaction
from app.payments.tests.conftest import make_user
from app.wallet.balances import wallet_balance


async def _intent(db, user, amount=20000):
    intent, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=amount, currency="NGN", purpose="wallet_funding"
    )
    await db.flush()
    return intent


async def test_initialize_attempt_moves_intent_to_pending(db):
    user = await make_user(db)
    intent = await _intent(db, user)
    attempt, created = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.commit()

    assert created is True
    assert attempt.status == "pending"
    assert attempt.provider == "console"
    assert attempt.provider_reference.startswith("console:")
    assert intent.status == "pending"


async def test_initialize_attempt_rejects_unknown_provider_and_method(db):
    user = await make_user(db)
    intent = await _intent(db, user)
    with pytest.raises(ProviderConfigurationError):
        await initialize_payment_attempt(
            db, intent_id=intent.id, user_id=user.id, provider="bogus", method_type="card"
        )
    with pytest.raises(PaymentInvalidState):
        await initialize_payment_attempt(
            db, intent_id=intent.id, user_id=user.id, provider="console", method_type="crypto"
        )


async def test_initialize_attempt_requires_fundable_intent(db):
    user = await make_user(db)
    intent = await _intent(db, user)
    await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.commit()
    from app.payments.services.intents import cancel_payment_intent

    await cancel_payment_intent(db, intent_id=intent.id, user_id=user.id)
    await db.commit()
    with pytest.raises(PaymentInvalidState):
        await initialize_payment_attempt(
            db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
        )


async def test_verify_success_credits_wallet_exactly_once(db):
    user = await make_user(db)
    intent = await _intent(db, user, amount=20000)
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.flush()

    attempt, status, _ = await verify_payment_attempt(db, attempt_id=attempt.id, user_id=user.id)
    await db.commit()

    assert status == "succeeded"
    assert attempt.status == "succeeded"
    intent = await repository.get_payment_intent(db, intent.id)
    assert intent.status == "succeeded"

    ledger = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert len(ledger) == 1
    assert ledger[0].transaction_type == "wallet_credit"

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 20000
    assert balance.available == 20000

    provider_txns = (
        (
            await db.execute(
                select(ProviderTransaction).where(
                    ProviderTransaction.payment_attempt_id == attempt.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(provider_txns) == 1


async def test_verify_replay_absorbs_second_finalize(db):
    user = await make_user(db)
    intent = await _intent(db, user, amount=20000)
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.flush()

    attempt1, status, _ = await verify_payment_attempt(db, attempt_id=attempt.id, user_id=user.id)
    await db.commit()

    attempt2, status2, _ = await verify_payment_attempt(db, attempt_id=attempt.id, user_id=user.id)
    await db.commit()

    assert status2 == "succeeded"
    ledger = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert len(ledger) == 1

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 20000


async def test_verify_ownership_scoped(db):
    user = await make_user(db)
    stranger = await make_user(
        db, "Stranger2", phone="+2349199999992", email="stranger2@example.com"
    )
    intent = await _intent(db, user)
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.flush()
    with pytest.raises(PaymentAttemptNotFound):
        await verify_payment_attempt(db, attempt_id=attempt.id, user_id=stranger.id)


async def test_amount_mismatch_is_controlled_failure_no_credit(db, monkeypatch):
    """Spec §60: intent ₦20,000 vs provider ₦19,000 -> controlled state, no credit."""
    user = await make_user(db)
    intent = await _intent(db, user, amount=20000)
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.flush()

    class _ShortProvider:
        provider_name = "console"

        async def verify_payment(self, *, provider_reference, amount_minor, currency):
            return ProviderVerification(
                state=ProviderTransactionState(
                    provider_reference=provider_reference,
                    status="success",
                    amount_minor=19000,
                    currency=currency,
                )
            )

    monkeypatch.setattr(
        "app.payments.services.attempts.get_payment_provider", lambda _p: _ShortProvider()
    )

    with pytest.raises(ProviderAmountMismatch):
        await verify_payment_attempt(db, attempt_id=attempt.id, user_id=user.id)
    await db.commit()

    attempt = await repository.get_payment_attempt(db, attempt.id)
    assert attempt.status == "failed"
    assert attempt.error_code == "provider_amount_mismatch"
    intent = await repository.get_payment_intent(db, intent.id)
    assert intent.status == "failed"

    ledger = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert ledger == []

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 0


async def test_provider_timeout_is_unknown_never_failed(db, monkeypatch):
    """Spec §61: provider timeout -> 'unknown', never 'failed'."""
    user = await make_user(db)
    intent = await _intent(db, user, amount=20000)
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.flush()

    class _TimeoutProvider:
        provider_name = "console"

        async def verify_payment(self, *, provider_reference, amount_minor, currency):
            raise ProviderUnavailable(detail="Simulated timeout")

    monkeypatch.setattr(
        "app.payments.services.attempts.get_payment_provider", lambda _p: _TimeoutProvider()
    )

    attempt, status, _ = await verify_payment_attempt(db, attempt_id=attempt.id, user_id=user.id)
    await db.commit()

    assert status == "unknown"
    assert attempt.status == "unknown"
    intent = await repository.get_payment_intent(db, intent.id)
    assert intent.status == "unknown"
    assert intent.failed_at is None

    ledger = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert ledger == []


async def test_finalize_absorb_when_ledger_replay_created_false(db, monkeypatch):
    """Duplicate finalize: wallet idempotency absorbs; one ledger row holds."""
    user = await make_user(db)
    intent = await _intent(db, user, amount=20000)
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.flush()

    state = ProviderTransactionState(
        provider_reference=attempt.provider_reference,
        status="success",
        amount_minor=20000,
        currency="NGN",
    )
    await finalize_successful_payment(db, intent=intent, attempt=attempt, state=state)
    await db.commit()

    # Second pass with a fresh loaded attempt/intent: fully absorbed.
    intent2 = await repository.get_payment_intent(db, intent.id)
    attempt2 = await repository.get_payment_attempt(db, attempt.id)
    await finalize_successful_payment(db, intent=intent2, attempt=attempt2, state=state)
    await db.commit()

    rows = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1

    provider_txns = (
        (
            await db.execute(
                select(ProviderTransaction).where(
                    ProviderTransaction.payment_attempt_id == attempt.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(provider_txns) == 1
