"""Webhook tests: receipt, signatures, duplicates (spec §58), concurrency
(spec §59), amount mismatch (spec §60) and unknown-reference handling."""

import asyncio
import hashlib
import hmac
import json
import uuid

import pytest
from sqlalchemy import select

from app.db.base import async_session_factory
from app.payments import events as payment_events
from app.payments import repository
from app.payments.exceptions import WebhookInvalidSignature, WebhookEventNotFound
from app.payments.models import ProviderTransaction
from app.payments.services.webhooks import process_webhook_event, receive_webhook
from app.trust.models import OutboxEvent
from app.wallet.models import Transaction
from app.wallet.balances import wallet_balance
from app.payments.tests.conftest import funded_intent, make_user
from app.payments.services.intents import create_payment_intent
from app.payments.services.attempts import initialize_payment_attempt


def _console_payload(
    *,
    provider_reference: str,
    intent_reference: str,
    amount_minor: int = 20000,
    event_type: str = "console.success",
    status: str = "success",
) -> dict:
    return {
        "provider_reference": provider_reference,
        "payment_reference": intent_reference,
        "amount_minor": amount_minor,
        "currency": "NGN",
        "event_type": event_type,
        "status": status,
    }


async def _pending_attempt(db, user, amount_minor: int = 20000):
    """Intent + initialized attempt, NOT yet verified (money not moved)."""
    intent, _ = await create_payment_intent(
        db, user_id=user.id, amount_minor=amount_minor, currency="NGN", purpose="wallet_funding"
    )
    attempt, _ = await initialize_payment_attempt(
        db, intent_id=intent.id, user_id=user.id, provider="console", method_type="card"
    )
    await db.commit()
    return intent, attempt


async def test_receive_webhook_persists_then_processing_credits(db):
    user = await make_user(db)
    intent, attempt = await _pending_attempt(db, user)

    payload = _console_payload(
        provider_reference=attempt.provider_reference, intent_reference=intent.reference
    )
    raw = json.dumps(payload).encode()
    event, outcome = await receive_webhook(
        db, provider="console", headers={"content-type": "application/json"}, raw_body=raw
    )
    assert outcome == "new"
    assert event.signature_verified is True
    assert event.processing_status == "pending"
    event = await process_webhook_event(db, webhook_event_id=event.id)
    await db.commit()

    assert event.processing_status == "processed"
    intent = await repository.get_payment_intent(db, intent.id)
    assert intent.status == "succeeded"
    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 20000


async def test_duplicate_webhooks_single_effect(db):
    """Spec §58: 4 identical deliveries -> 1 webhook processed, 1 ledger txn, 1 effect."""
    user = await make_user(db)
    intent, attempt = await _pending_attempt(db, user)

    payload = _console_payload(
        provider_reference=attempt.provider_reference, intent_reference=intent.reference
    )
    raw = json.dumps(payload).encode()
    headers = {"content-type": "application/json"}

    first, outcome1 = await receive_webhook(db, provider="console", headers=headers, raw_body=raw)
    assert outcome1 == "new"
    await process_webhook_event(db, webhook_event_id=first.id)
    await db.commit()

    outcomes = []
    other_events = []
    for _ in range(3):
        ev, outcome = await receive_webhook(db, provider="console", headers=headers, raw_body=raw)
        outcomes.append(outcome)
        other_events.append(ev)
    assert outcomes == ["duplicate", "duplicate", "duplicate"]
    assert other_events[0].id == first.id
    await db.commit()

    intent = await repository.get_payment_intent(db, intent.id)
    assert intent.status == "succeeded"

    ledger = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert len(ledger) == 1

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

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 20000


async def test_concurrent_delivery_is_exactly_once(db):
    """Spec §59: two workers processing the same pending webhook converge."""
    user = await make_user(db)
    intent, attempt = await _pending_attempt(db, user)

    payload = _console_payload(
        provider_reference=attempt.provider_reference, intent_reference=intent.reference
    )
    raw = json.dumps(payload).encode()

    async with async_session_factory() as seed:
        event, _ = await receive_webhook(
            seed, provider="console", headers={"content-type": "application/json"}, raw_body=raw
        )
        await seed.commit()
        event_id = event.id

    async def _process():
        async with async_session_factory() as session:
            await process_webhook_event(session, webhook_event_id=event_id)
            await session.commit()

    await asyncio.gather(_process(), _process())

    async with async_session_factory() as check:
        event = await repository.get_webhook_event(check, event_id)
        assert event.processing_status == "processed"

        ledger = (
            (await check.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
            .scalars()
            .all()
        )
        assert len(ledger) == 1

        provider_txns = (
            (
                await check.execute(
                    select(ProviderTransaction).where(
                        ProviderTransaction.payment_attempt_id == attempt.id
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(provider_txns) == 1

        balance = await wallet_balance(check, intent.wallet_id)
        assert balance.ledger_balance == 20000


async def test_webhook_amount_mismatch_is_controlled_no_credit(db):
    """Spec §60: provider claims ₦19,000 against a ₦20,000 intent: no credit."""
    user = await make_user(db)
    intent, attempt = await _pending_attempt(db, user)

    payload = _console_payload(
        provider_reference=attempt.provider_reference,
        intent_reference=intent.reference,
        amount_minor=19000,
    )
    raw = json.dumps(payload).encode()
    event, _ = await receive_webhook(
        db, provider="console", headers={"content-type": "application/json"}, raw_body=raw
    )
    event = await process_webhook_event(db, webhook_event_id=event.id)
    await db.commit()

    assert event.processing_status == "failed"
    assert event.error_code == "provider_amount_mismatch"

    # Operator alerting: the failure emits a payment.webhook_failed.v1 event.
    alerts = (
        await db.execute(
            select(OutboxEvent).where(
                OutboxEvent.event_type == payment_events.event_type_with_version(
                    payment_events.EVENT_WEBHOOK_FAILED
                )
            )
        )
    ).scalars().all()
    assert len(alerts) == 1
    assert alerts[0].payload.get("error_code") == "provider_amount_mismatch"
    assert alerts[0].payload.get("webhook_event_id") == str(event.id)

    intent = await repository.get_payment_intent(db, intent.id)
    assert intent.status == "pending"  # untouched by the mismatch
    assert intent.failed_at is None

    ledger = (
        (await db.execute(select(Transaction).where(Transaction.reference_id == intent.id)))
        .scalars()
        .all()
    )
    assert ledger == []

    balance = await wallet_balance(db, intent.wallet_id)
    assert balance.ledger_balance == 0


async def test_webhook_unknown_reference_is_skipped(db):
    raw = json.dumps(
        {
            "provider_reference": "console:nope:1",
            "payment_reference": "ajp_missing",
            "amount_minor": 100,
            "event_type": "console.success",
        }
    ).encode()
    event, _ = await receive_webhook(
        db, provider="console", headers={"content-type": "application/json"}, raw_body=raw
    )
    event = await process_webhook_event(db, webhook_event_id=event.id)
    await db.commit()
    assert event.processing_status == "skipped"
    assert event.error_code == "unknown_reference"

    # Unknown references are money-relevant: an alert event is emitted too.
    alerts = (
        await db.execute(
            select(OutboxEvent).where(
                OutboxEvent.event_type == payment_events.event_type_with_version(
                    payment_events.EVENT_WEBHOOK_FAILED
                )
            )
        )
    ).scalars().all()
    assert len(alerts) == 1
    assert alerts[0].payload.get("error_code") == "unknown_reference"


async def test_process_unknown_webhook_id_raises(db):
    with pytest.raises(WebhookEventNotFound):
        await process_webhook_event(db, webhook_event_id=uuid.uuid4())


async def test_receive_webhook_dedupes_same_payload_without_event_id(db):
    """Providers without an event id dedupe by payload hash."""
    user = await make_user(db)
    intent, attempt = await funded_intent(db, user, amount_minor=20000)

    payload = {
        "provider_reference": attempt.provider_reference,
        "payment_reference": intent.reference,
        "amount_minor": 20000,
        "event_type": "console.legacy",
    }
    raw = json.dumps(payload).encode()
    first, o1 = await receive_webhook(
        db, provider="console", headers={"content-type": "application/json"}, raw_body=raw
    )
    second, o2 = await receive_webhook(
        db, provider="console", headers={"content-type": "application/json"}, raw_body=raw
    )
    assert o1 == "new"
    assert o2 == "duplicate"
    assert first.id == second.id


async def test_invalid_signature_rejected_for_hard_providers(monkeypatch):
    """Paystack adapter: bad HMAC-SHA512 must raise WebhookInvalidSignature."""
    from app.payments.providers.paystack import make_paystack_provider

    monkeypatch.setattr(
        "app.payments.providers.paystack.settings.paystack_secret_key", "test-secret"
    )

    body = json.dumps({"event": "charge.success", "data": {"reference": "ajp_x"}}).encode()
    provider = make_paystack_provider()
    with pytest.raises(WebhookInvalidSignature):
        await provider.verify_webhook(headers={}, raw_body=body)
    with pytest.raises(WebhookInvalidSignature):
        await provider.verify_webhook(headers={"x-paystack-signature": "deadbeef"}, raw_body=body)

    expected = hmac.new(b"test-secret", body, hashlib.sha512).hexdigest()
    envelope = await provider.verify_webhook(
        headers={"x-paystack-signature": expected}, raw_body=body
    )
    assert envelope.provider == "paystack"
    assert envelope.payment_reference == "ajp_x"
