"""End-to-end outbox tests for contribution payments.

These reproduce the C1 failure mode from docs/CODE_REVIEW_FINDINGS.md: a
``payment.succeeded.v1`` event must survive the outbox round-trip with a
*string* event_id (the idempotency table primary key is VARCHAR, and a
``uuid.UUID`` used to crash the subscriber with an asyncpg DataError), and a
failing subscriber must be retried by the drainer instead of the event being
marked processed and silently dropped.

Setup mimics the real payments bridge: the member's wallet is credited as the
payments context would, and the payment.succeeded event is enqueued in the same
transaction. Delivery then goes through the actual outbox drainer (enqueue ->
drain_batch -> in-process bus -> contributions subscriber).
"""

from datetime import datetime, timezone
import uuid

import pytest
from sqlalchemy import select

from app.contributions import repository
from app.contributions.constants import OBLIGATION_PAID
from app.contributions.models import ContributionObligation, ProcessedContributionEvent
from app.contributions.subscriber import register_contribution_subscribers
from app.contributions.tests.conftest import make_plan, make_user
from app.contributions.service import (
    create_obligation_payment_intent,
    reconcile_paid_contributions,
)
from app.payments import events as payment_events
from app.payments.constants import INTENT_SUCCEEDED
from app.payments.services.intents import create_payment_intent
from app.shared.events import clear_subscribers
from app.trust.models import OutboxEvent
from app.trust.outbox import MAX_OUTBOX_ATTEMPTS, drain_batch
from app.wallet import repository as wallet_repository
from app.wallet.balances import wallet_balance
from app.wallet.service import credit_wallet


@pytest.fixture(autouse=True)
async def _subscribers(clean_tables):
    register_contribution_subscribers()
    yield
    clear_subscribers()


async def _drain(session) -> int:
    processed = await drain_batch(session)
    await session.commit()
    return processed


async def _enqueue_paid_obligation(session):
    """Create a circle + plan, credit the member's wallet as the payments
    bridge would, and enqueue the payment.succeeded.v1 outbox event.

    Returns (member, obligation, event) — nothing is drained yet.
    """
    users = [await make_user(session, "Org"), await make_user(session, "Member")]
    circle, memberships = await make_plan(session, users)
    member = memberships[1]

    obligations = await repository.list_user_obligations(session, member.user_id)
    obligation = obligations[0]

    intent, _ = await create_obligation_payment_intent(
        session, obligation_id=obligation.id, user_id=member.user_id
    )
    await credit_wallet(
        session,
        user_id=member.user_id,
        amount_kobo=obligation.amount_minor,
        currency=obligation.currency,
        reference_type="payment_intent",
        reference_id=intent.id,
        description="Wallet funding for contribution",
        correlation_id=str(uuid.uuid4()),
        idempotency_key=f"payment:{intent.id}:fund",
        created_by=member.user_id,
    )
    event = await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_SUCCEEDED,
        user_id=member.user_id,
        source="payments",
        reason="payment succeeded",
        payload=payment_events.payment_payload(
            payment_id=uuid.uuid4(),
            payment_intent_id=intent.id,
            user_id=member.user_id,
            amount_minor=obligation.amount_minor,
            currency=obligation.currency,
            status="succeeded",
        ),
    )
    await session.commit()
    return member, obligation, event


async def test_drainer_records_paid_obligation_and_encumbers_funds(db):
    member, obligation, event = await _enqueue_paid_obligation(db)

    # The outbox row round-trips the event_id as a UUID; the drained envelope
    # must normalize it back to the same string the producer created.
    outbox_row = (
        await db.execute(select(OutboxEvent).where(OutboxEvent.event_id == event.event_id))
    ).scalar_one()
    assert str(outbox_row.event_id) == str(event.event_id)

    assert await _drain(db) >= 1

    # The subscriber commits in its own session: refresh the row it wrote.
    await db.refresh(obligation)
    assert obligation.status == OBLIGATION_PAID
    assert obligation.paid_at is not None

    # Exactly-once marker keyed on the string event_id.
    processed = (
        await db.execute(
            select(ProcessedContributionEvent).where(
                ProcessedContributionEvent.event_id == str(event.event_id)
            )
        )
    ).scalar_one_or_none()
    assert processed is not None
    assert processed.event_id == str(event.event_id)

    # The funds are encumbered: an active hold pins the contribution amount.
    hold = await wallet_repository.get_hold_by_reference(
        db, "contribution_obligation", obligation.id
    )
    assert hold is not None
    assert hold.status == "active"
    assert hold.amount == obligation.amount_minor

    wallet = await wallet_repository.get_default_wallet(db, member.user_id, "NGN")
    balance = await wallet_balance(db, wallet.id)
    assert balance.ledger_balance == obligation.amount_minor
    assert balance.held == obligation.amount_minor
    assert balance.available == 0

    # The drainer marked the event processed (no reprocessing).
    assert outbox_row.processed_at is not None

    # Re-drain: the payment event is not re-applied (exactly-once).
    await _drain(db)
    await db.refresh(obligation)
    processed_count = list(
        (
            await db.execute(
                select(ProcessedContributionEvent).where(
                    ProcessedContributionEvent.event_id == str(event.event_id)
                )
            )
        ).scalars()
    )
    assert len(processed_count) == 1
    assert obligation.status == OBLIGATION_PAID


async def test_failed_subscriber_is_retried_not_marked_processed(db, monkeypatch):
    member, obligation, event = await _enqueue_paid_obligation(db)

    async def _boom(*args, **kwargs):
        raise RuntimeError("simulated subscriber failure")

    monkeypatch.setattr("app.contributions.service.apply_succeeded_payment", _boom)
    await _drain(db)

    outbox_row = (
        await db.execute(select(OutboxEvent).where(OutboxEvent.event_id == event.event_id))
    ).scalar_one()
    # Failure is recorded and the event is NOT marked processed -> retried next sweep.
    assert outbox_row.processed_at is None
    assert outbox_row.attempts == 1
    assert "simulated subscriber failure" in (outbox_row.last_error or "")

    await db.refresh(obligation)
    assert obligation.status != OBLIGATION_PAID

    # Restore the real subscriber: the next sweep succeeds.
    monkeypatch.undo()
    await _drain(db)

    await db.refresh(obligation)
    assert obligation.status == OBLIGATION_PAID
    hold = await wallet_repository.get_hold_by_reference(
        db, "contribution_obligation", obligation.id
    )
    assert hold is not None and hold.status == "active"


async def test_dead_lettered_event_stops_hot_looping(db, monkeypatch):
    member, obligation, event = await _enqueue_paid_obligation(db)

    async def _boom(*args, **kwargs):
        raise RuntimeError("permanent subscriber failure")

    monkeypatch.setattr("app.contributions.service.apply_succeeded_payment", _boom)

    # Nearly at the cap: the sweep retries once more, then the row is skipped.
    outbox_row = (
        await db.execute(select(OutboxEvent).where(OutboxEvent.event_id == event.event_id))
    ).scalar_one()
    outbox_row.attempts = MAX_OUTBOX_ATTEMPTS - 1
    outbox_row.last_error = "previous failures"
    await db.commit()

    await _drain(db)
    await db.refresh(outbox_row)
    assert outbox_row.attempts == MAX_OUTBOX_ATTEMPTS
    assert outbox_row.processed_at is None

    # Second sweep: the dead-lettered row is no longer selected (no retry spin).
    await _drain(db)
    await db.refresh(outbox_row)
    assert outbox_row.attempts == MAX_OUTBOX_ATTEMPTS
    assert outbox_row.processed_at is None

    await db.refresh(obligation)
    assert obligation.status != OBLIGATION_PAID


async def test_obligation_intent_auto_creates_wallet_for_walletless_member(db):
    """C2: a member with no wallet can pay a contribution without stranding
    the money — creating the contribution intent materializes the default
    wallet, so verify/finalize can always credit it."""
    user = await make_user(db, "NoWallet")
    await db.commit()

    assert await wallet_repository.get_default_wallet(db, user.id, "NGN") is None

    intent, created = await create_payment_intent(
        db,
        user_id=user.id,
        amount_minor=50_000,
        currency="NGN",
        purpose="circle_contribution",
    )
    await db.commit()
    assert created
    assert intent.wallet_id is not None

    wallet = await wallet_repository.get_default_wallet(db, user.id, "NGN")
    assert wallet is not None
    assert wallet.id == intent.wallet_id


async def test_reconciliation_applies_paid_but_unrecorded_contribution(db):
    """M6: a contribution the provider confirmed but whose event was lost is
    re-applied by the reconciliation sweep — obligation reaches PAID and the
    funds are encumbered, without any manual intervention."""
    users = [await make_user(db, "OrgR"), await make_user(db, "MemberR")]
    circle, memberships = await make_plan(db, users)
    member = memberships[1]

    obligations = await repository.list_user_obligations(db, member.user_id)
    obligation = obligations[0]

    intent, _ = await create_obligation_payment_intent(
        db, obligation_id=obligation.id, user_id=member.user_id
    )
    await credit_wallet(
        db,
        user_id=member.user_id,
        amount_kobo=obligation.amount_minor,
        currency=obligation.currency,
        reference_type="payment_intent",
        reference_id=intent.id,
        description="Wallet funding for contribution",
        correlation_id=str(uuid.uuid4()),
        idempotency_key=f"payment:{intent.id}:fund",
        created_by=member.user_id,
    )
    # Simulate the lost-event window: the provider confirmed (intent
    # succeeded, wallet credited) but the payment.succeeded.v1 event never
    # reached the contributions subscriber.
    intent.status = INTENT_SUCCEEDED
    intent.succeeded_at = datetime.now(timezone.utc)
    await db.commit()

    assert obligation.status != OBLIGATION_PAID

    result = await reconcile_paid_contributions(limit=10)
    assert result["applied"] == 1
    assert result["failed"] == 0

    await db.refresh(obligation)
    assert obligation.status == OBLIGATION_PAID
    assert obligation.paid_at is not None

    hold = await wallet_repository.get_hold_by_reference(
        db, "contribution_obligation", obligation.id
    )
    assert hold is not None and hold.status == "active"
    assert hold.amount == obligation.amount_minor

    # Idempotent: a second sweep finds nothing new to apply.
    second = await reconcile_paid_contributions(limit=10)
    assert second["applied"] == 0
    assert second["already_paid"] == 1


async def test_reconciliation_reports_persistent_failure_without_aborting(db):
    """M6: an obligation that cannot be encumbered (funds never landed) is
    reported as failed per intent and does not abort the batch."""
    users = [await make_user(db, "OrgF"), await make_user(db, "MemberF")]
    circle, memberships = await make_plan(db, users)
    member = memberships[1]

    obligations = await repository.list_user_obligations(db, member.user_id)
    obligation = obligations[0]

    intent, _ = await create_obligation_payment_intent(
        db, obligation_id=obligation.id, user_id=member.user_id
    )
    # Provider confirmed but the wallet was NEVER credited (or the funds were
    # spent): intent succeeded, nothing to hold -> the sweep must flag, not crash.
    intent.status = INTENT_SUCCEEDED
    intent.succeeded_at = datetime.now(timezone.utc)
    await db.commit()

    result = await reconcile_paid_contributions(limit=10)
    assert result["applied"] == 0
    assert result["failed"] == 1

    await db.refresh(obligation)
    assert obligation.status != OBLIGATION_PAID
    assert (await db.get(ContributionObligation, obligation.id)).status != OBLIGATION_PAID
