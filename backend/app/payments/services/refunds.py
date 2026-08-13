"""Refund service: separate lifecycle from the original payment.

A refund only exists against a SUCCEEDED intent and its succeeded attempt. The
wallet movement is compensating and strictly post-verification: the provider
must return a success result BEFORE the compensating debit_wallet posts, and
the refund row only reaches `succeeded` when the ledger transaction exists
(ledger_transaction_id). Provider statuses:

    success        -> immediate compensating debit (refund 'succeeded')
    pending_review -> no money moves yet; ops confirms via confirm_refund
    failed         -> refund 'failed', no debit
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.payments import events as payment_events
from app.payments import repository
from app.payments.constants import (
    REFUND_FAILED,
    REFUND_PROCESSING,
    REFUND_REQUESTED,
    REFUND_SUCCEEDED,
    REFUND_TRANSITIONS,
)
from app.payments.exceptions import (
    PaymentInvalidState,
    PaymentNotSucceeded,
    RefundAlreadyProcessed,
    RefundNotFound,
)
from app.payments.models import PaymentAttempt, Refund
from app.payments.services.intents import get_payment_intent_for_user
from app.wallet.service import debit_wallet


def _refund_idempotency_key(intent_id: uuid.UUID, amount_minor: int) -> str:
    return f"refund:{intent_id}:{amount_minor}"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _succeeded_attempt(session: AsyncSession, intent_id: uuid.UUID) -> PaymentAttempt | None:
    for attempt in await repository.list_intent_attempts(session, intent_id):
        if attempt.status == "succeeded":
            return attempt
    return None


def _map_refund_status(result_status: str) -> str:
    """Map the provider refund result to the canonical refund status."""
    if result_status == "success":
        return REFUND_PROCESSING  # debit happens next; only then 'succeeded'
    if result_status in ("failed", "unavailable"):
        return REFUND_FAILED
    return REFUND_REQUESTED  # pending_review and anything unknown: ops holds it


async def request_refund(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    intent_id: uuid.UUID,
    amount_minor: int | None = None,
    reason: str | None = None,
    correlation_id: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> tuple[Refund, bool]:
    """Request a refund against a succeeded intent. Idempotent per intent+amount."""
    intent = await get_payment_intent_for_user(session, intent_id, user_id)
    if intent.status != "succeeded":
        raise PaymentNotSucceeded()
    attempt = await _succeeded_attempt(session, intent.id)
    if attempt is None:
        raise PaymentNotSucceeded(detail="No succeeded payment attempt found for this intent")

    amount = amount_minor if amount_minor is not None else intent.amount_minor
    if (
        not isinstance(amount, int)
        or isinstance(amount, bool)
        or amount < 1
        or amount > intent.amount_minor
    ):
        raise PaymentInvalidState(
            detail=f"Refund amount must be between 1 and {intent.amount_minor} minor units"
        )

    idempotency_key = _refund_idempotency_key(intent.id, amount)
    for existing in await repository.list_intent_refunds(session, intent.id):
        if (
            existing.amount_minor == amount
            and existing.currency == intent.currency
            and existing.status != REFUND_FAILED
        ):
            return existing, False

    from app.payments.providers.factory import get_payment_provider

    provider_obj = get_payment_provider(attempt.provider)
    result = await provider_obj.refund_payment(
        provider_reference=attempt.provider_reference,
        amount_minor=amount,
        currency=intent.currency,
        reason=reason or f"Refund for {intent.reference}",
    )

    refund = Refund(
        payment_intent_id=intent.id,
        payment_attempt_id=attempt.id,
        provider=attempt.provider,
        provider_reference=result.provider_refund_reference,
        amount_minor=amount,
        currency=intent.currency,
        status=_map_refund_status(result.status),
        reason=reason,
        idempotency_key=idempotency_key,
        metadata_={**(result.metadata or {}), "intent_reference": intent.reference},
    )
    session.add(refund)
    await session.flush()

    await repository.record_payment_audit(
        session,
        action="payment.refund_requested",
        entity_type="refund",
        entity_id=refund.id,
        user_id=user_id,
        actor_user_id=actor_user_id or user_id,
        payment_intent_id=intent.id,
        reason=reason,
        correlation_id=correlation_id,
        details=f"amount={amount} {intent.currency} status={refund.status}",
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_REFUND_REQUESTED,
        user_id=user_id,
        source="payments",
        reason=reason or f"refund for {intent.reference}",
        correlation_id=correlation_id,
        payload=payment_events.payment_payload(
            payment_id=refund.id,
            payment_intent_id=intent.id,
            payment_attempt_id=attempt.id,
            user_id=user_id,
            provider=attempt.provider,
            provider_reference=attempt.provider_reference,
            amount_minor=amount,
            currency=intent.currency,
            correlation_id=correlation_id,
            status=refund.status,
        ),
    )

    if refund.status == REFUND_PROCESSING:
        await _debit_and_succeed(
            session,
            refund=refund,
            intent_id=intent.id,
            user_id=intent.user_id,
            correlation_id=correlation_id,
            actor=actor_user_id,
        )
    return refund, True


async def confirm_refund(
    session: AsyncSession,
    *,
    refund_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    correlation_id: str | None = None,
) -> Refund:
    """Ops/verify path: execute and settle a refund held for review."""
    refund = await repository.get_refund(session, refund_id)
    if refund is None:
        raise RefundNotFound()
    if refund.status == REFUND_SUCCEEDED:
        return refund
    if refund.status == REFUND_FAILED:
        raise RefundAlreadyProcessed(detail="Refund already failed; request a new one")

    intent = await repository.get_payment_intent(session, refund.payment_intent_id)
    if intent is None:
        raise PaymentNotSucceeded(detail="Original payment intent no longer exists")
    await _debit_and_succeed(
        session,
        refund=refund,
        intent_id=intent.id,
        user_id=intent.user_id,
        correlation_id=correlation_id,
        actor=actor_user_id,
    )
    return refund


async def _debit_and_succeed(
    session: AsyncSession,
    *,
    refund: Refund,
    intent_id: uuid.UUID,
    user_id: uuid.UUID,
    correlation_id: str | None,
    actor: uuid.UUID | None,
) -> None:
    """Compensating wallet movement; 'succeeded' only when the ledger moved."""
    if refund.status == REFUND_REQUESTED:
        repository.transition(refund, REFUND_REQUESTED, REFUND_PROCESSING, REFUND_TRANSITIONS)
    txn, created = await debit_wallet(
        session,
        user_id=user_id,
        amount_kobo=refund.amount_minor,
        currency=refund.currency,
        reference_type="refund",
        reference_id=refund.id,
        description=f"Refund for payment intent {intent_id}",
        correlation_id=correlation_id,
        idempotency_key=f"refund:{refund.id}:debit",
        created_by=actor or user_id,
        metadata={"refund_id": str(refund.id)},
    )
    if not created:
        return  # ledger replay without new movement: nothing more to do
    refund.ledger_transaction_id = txn.id
    refund.completed_at = _utcnow()
    repository.transition(refund, REFUND_PROCESSING, REFUND_SUCCEEDED, REFUND_TRANSITIONS)
    await repository.record_payment_audit(
        session,
        action="payment.refund_succeeded",
        entity_type="refund",
        entity_id=refund.id,
        user_id=user_id,
        payment_intent_id=intent_id,
        correlation_id=correlation_id,
        details=f"ledger_txn={txn.id} amount={refund.amount_minor} {refund.currency}",
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_REFUNDED,
        user_id=user_id,
        source="payments",
        reason="refund settled",
        correlation_id=correlation_id,
        payload=payment_events.payment_payload(
            payment_id=refund.id,
            payment_intent_id=intent_id,
            user_id=user_id,
            provider=refund.provider,
            amount_minor=refund.amount_minor,
            currency=refund.currency,
            correlation_id=correlation_id,
            status=REFUND_SUCCEEDED,
        ),
    )
