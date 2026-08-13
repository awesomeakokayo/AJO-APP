"""Refund tests: lifecycle, compensation without double-movement (spec §62),
idempotency, pending-review ops path, insufficient-funds guard."""

import uuid

import pytest
from sqlalchemy import select

from app.payments.exceptions import (
    PaymentInvalidState,
    PaymentNotSucceeded,
    RefundAlreadyProcessed,
    RefundNotFound,
)
from app.payments.providers.base import ProviderRefundResult
from app.payments.services.refunds import confirm_refund, request_refund
from app.wallet.models import Transaction
from app.wallet.balances import wallet_balance
from app.wallet.exceptions import InsufficientFunds
from app.payments.tests.conftest import make_user, funded_intent


class _ReviewProvider:
    """Provider stub that keeps refunds for manual/ops review."""

    async def refund_payment(self, *, provider_reference, amount_minor, currency, reason):
        return ProviderRefundResult(
            provider_refund_reference=None, status="pending_review", metadata={"note": "ops"}
        )


async def test_refund_success_compensates_wallet_exactly_once(db):
    """Spec §62: refund + repeated refund webhook -> ONE compensating txn."""
    user = await make_user(db)
    intent, attempt = await funded_intent(db, user, amount_minor=20000)

    refund, created = await request_refund(
        db, user_id=user.id, intent_id=intent.id, reason="Test refund"
    )
    await db.commit()
    assert created is True
    assert refund.status == "succeeded"
    assert refund.ledger_transaction_id is not None

    replayed, created_again = await request_refund(
        db, user_id=user.id, intent_id=intent.id, reason="Test refund"
    )
    await db.commit()
    assert created_again is False
    assert replayed.id == refund.id

    # One compensating debit transaction, and the balance reflects it.
    debits = (
        (
            await db.execute(
                select(Transaction).where(
                    Transaction.reference_type == "refund",
                    Transaction.reference_id == refund.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(debits) == 1
    assert debits[0].transaction_type == "wallet_debit"

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 0


async def test_refund_partial_leaves_remainder(db):
    user = await make_user(db)
    intent, _ = await funded_intent(db, user, amount_minor=20000)

    refund, _ = await request_refund(db, user_id=user.id, intent_id=intent.id, amount_minor=5000)
    await db.commit()
    assert refund.status == "succeeded"

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 15000


async def test_refund_requires_succeeded_intent(db):
    user = await make_user(db)
    from app.payments.services.intents import create_payment_intent

    intent, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=1000, currency="NGN", purpose="wallet_funding"
    )
    await db.commit()
    with pytest.raises(PaymentNotSucceeded):
        await request_refund(db, user_id=user.id, intent_id=intent.id)


async def test_refund_amount_validation(db):
    user = await make_user(db)
    intent, _ = await funded_intent(db, user, amount_minor=20000)
    with pytest.raises(PaymentInvalidState):
        await request_refund(db, user_id=user.id, intent_id=intent.id, amount_minor=20001)
    with pytest.raises(PaymentInvalidState):
        await request_refund(db, user_id=user.id, intent_id=intent.id, amount_minor=0)


async def test_refund_provider_failure_marks_failed_no_debit(db):
    user = await make_user(db)
    intent, _ = await funded_intent(db, user, amount_minor=20000, mode="refund_fail")

    refund, created = await request_refund(
        db, user_id=user.id, intent_id=intent.id, reason="failing refund"
    )
    await db.commit()
    assert created is True
    assert refund.status == "failed"
    assert refund.ledger_transaction_id is None

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 20000


async def test_refund_pending_review_held_then_ops_confirm(db, monkeypatch):
    """Bank-transfer/monnify style: provider keeps the refund for ops review."""
    user = await make_user(db)
    intent, _ = await funded_intent(db, user, amount_minor=20000)

    monkeypatch.setattr(
        "app.payments.providers.factory.get_payment_provider", lambda _p: _ReviewProvider()
    )

    refund, created = await request_refund(
        db, user_id=user.id, intent_id=intent.id, reason="review"
    )
    await db.commit()
    assert created is True
    assert refund.status == "requested"
    assert refund.ledger_transaction_id is None

    # The funds have NOT moved while held for review.
    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 20000

    confirmed = await confirm_refund(db, refund_id=refund.id, actor_user_id=user.id)
    await db.commit()
    assert confirmed.status == "succeeded"
    assert confirmed.ledger_transaction_id is not None

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 0


async def test_refund_confirm_idempotent_after_success(db, monkeypatch):
    user = await make_user(db)
    intent, _ = await funded_intent(db, user, amount_minor=20000)

    monkeypatch.setattr(
        "app.payments.providers.factory.get_payment_provider", lambda _p: _ReviewProvider()
    )

    refund, _ = await request_refund(db, user_id=user.id, intent_id=intent.id)
    await db.commit()
    await confirm_refund(db, refund_id=refund.id, actor_user_id=user.id)
    await db.commit()

    again = await confirm_refund(db, refund_id=refund.id, actor_user_id=user.id)
    await db.commit()
    assert again.status == "succeeded"

    debits = (
        (
            await db.execute(
                select(Transaction).where(
                    Transaction.reference_type == "refund",
                    Transaction.reference_id == refund.id,
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(debits) == 1


async def test_refund_failed_cannot_be_confirmed(db):
    user = await make_user(db)
    intent, _ = await funded_intent(db, user, amount_minor=20000, mode="refund_fail")
    refund, _ = await request_refund(db, user_id=user.id, intent_id=intent.id)
    await db.commit()
    with pytest.raises(RefundAlreadyProcessed):
        await confirm_refund(db, refund_id=refund.id, actor_user_id=user.id)


async def test_refund_missing_raises(db):
    with pytest.raises(RefundNotFound):
        await confirm_refund(db, refund_id=uuid.uuid4(), actor_user_id=None)


async def test_refund_never_overdraws_wallet(db, monkeypatch):
    """The compensating debit must fail loudly when funds were already spent."""
    user = await make_user(db)
    recipient = await make_user(db, "Recipient", phone="+2349199999993", email="rec@example.com")
    intent, _ = await funded_intent(db, user, amount_minor=20000)

    # Recipient needs a (funded) wallet for the transfer to land.
    from app.wallet.service import create_wallet, transfer_wallet

    await create_wallet(db, recipient.id, currency="NGN")
    await transfer_wallet(
        db,
        from_user_id=user.id,
        to_user_id=recipient.id,
        amount_kobo=20000,
        currency="NGN",
        idempotency_key=f"spend:{uuid.uuid4()}",
        description="spent it all",
    )
    await db.commit()

    with pytest.raises(InsufficientFunds):
        await request_refund(db, user_id=user.id, intent_id=intent.id)
    await db.commit()

    debits = (
        (
            await db.execute(
                select(Transaction).where(
                    Transaction.reference_type == "refund",
                )
            )
        )
        .scalars()
        .all()
    )
    assert debits == []  # nothing debited for an unexecutable refund
