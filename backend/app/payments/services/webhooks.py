"""Webhook service: persist -> verify -> process, idempotent end to end.

Receipt pipeline (all provider adapters verify the signature before returning
an envelope, so a row only exists with signature_verified=True):

    1. verify via the provider adapter (WebhookInvalidSignature on failure)
    2. persist WebhookEvent (unique provider_event_id absorbs replays)
    3. process: resolve intent/attempt by reference, enforce amount/currency/
       status integrity, then funnel success into attempts.finalize_successful_payment

Duplicates (spec §58) and concurrent deliveries (spec §59) converge to exactly
one financial effect: duplicate rows are absorbed before any work, and the
unique provider reference + wallet idempotency key guard the finalize path
under concurrency (IntegrityError -> rollback -> re-resolve -> absorb).

Concurrency note: finalize may roll the session back internally (absorbing a
duplicate ledger posting); every continuation point therefore re-queries its
rows by ID and all facts are captured from a fresh row before any side effect.
"""

import hashlib
import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.payments import events as payment_events
from app.payments import repository
from app.payments.constants import (
    ATTEMPT_SUCCEEDED,
    INTENT_SUCCEEDED,
    WEBHOOK_FAILED,
    WEBHOOK_PENDING,
    WEBHOOK_PROCESSED,
    WEBHOOK_SKIPPED,
    WEBHOOK_TRANSITIONS,
)
from app.payments.exceptions import WebhookEventNotFound
from app.payments.exceptions import (
    ProviderAmountMismatch,
    ProviderCurrencyMismatch,
    ProviderPaymentReferenceMismatch,
    ProviderUnavailable,
    ProviderVerificationFailed,
)
from app.payments.models import WebhookEvent
from app.payments.providers.base import WebhookEnvelope
from app.payments.providers.factory import get_payment_provider
from app.payments.services.attempts import finalize_successful_payment


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(raw_body: bytes) -> str:
    return hashlib.sha256(raw_body).hexdigest()


def _safe_envelope_metadata(envelope: WebhookEnvelope) -> dict:
    """Persistable provider facts (never secrets)."""
    return {
        "provider_reference": envelope.provider_reference,
        "amount_minor": envelope.amount_minor,
        "currency": envelope.currency,
        "status": envelope.status,
        "paid_at": envelope.paid_at.isoformat() if envelope.paid_at else None,
    }


# -------------------------------------------------------------------- receipt


async def receive_webhook(
    session: AsyncSession,
    *,
    provider: str,
    headers: dict[str, str],
    raw_body: bytes,
    correlation_id: str | None = None,
) -> tuple[WebhookEvent, str]:
    """Verify, persist and return a webhook event.

    Returns (event, "new") on first receipt or (existing_event, "duplicate")
    for an exact replay — the caller acknowledges 200 either way and the
    duplicate is never re-processed here.
    """
    # Provider adapters verify signatures internally; invalid ones raise
    # WebhookInvalidSignature and no envelope ever exists.
    provider_obj = get_payment_provider(provider)
    envelope = await provider_obj.verify_webhook(headers=headers, raw_body=raw_body)

    payload_hash = _sha256(raw_body)
    existing = await _find_existing(session, provider, envelope, payload_hash)
    if existing is not None:
        await repository.record_payment_audit(
            session,
            action="payment.webhook_duplicate",
            entity_type="webhook_event",
            entity_id=existing.id,
            correlation_id=correlation_id,
            details=f"provider={provider} event={envelope.provider_event_id}",
        )
        return existing, "duplicate"

    event = WebhookEvent(
        provider=provider,
        provider_event_id=envelope.provider_event_id,
        event_type=envelope.event_type,
        signature_verified=True,
        processing_status=WEBHOOK_PENDING,
        received_at=_utcnow(),
        payment_reference=envelope.payment_reference,
        payload_hash=payload_hash,
        metadata_=_safe_envelope_metadata(envelope),
    )
    session.add(event)
    await session.flush()

    await repository.record_payment_audit(
        session,
        action="payment.webhook_received",
        entity_type="webhook_event",
        entity_id=event.id,
        correlation_id=correlation_id,
        details=f"provider={provider} event={envelope.event_type} ref={envelope.payment_reference}",
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_WEBHOOK_RECEIVED,
        source="payments",
        reason="webhook received",
        correlation_id=correlation_id,
        payload={
            "webhook_event_id": str(event.id),
            "provider": provider,
            "event_type": envelope.event_type,
            "payment_reference": envelope.payment_reference,
            "provider_reference": envelope.provider_reference,
        },
    )
    return event, "new"


async def _find_existing(
    session: AsyncSession,
    provider: str,
    envelope: WebhookEnvelope,
    payload_hash: str,
) -> WebhookEvent | None:
    if envelope.provider_event_id:
        existing = await repository.get_webhook_event_by_provider_event_id(
            session, provider, envelope.provider_event_id
        )
        if existing is not None:
            return existing
    # Providers without an event id: dedupe by exact payload.
    from sqlalchemy import select

    return (
        await session.execute(
            select(WebhookEvent).where(
                WebhookEvent.provider == provider, WebhookEvent.payload_hash == payload_hash
            )
        )
    ).scalar_one_or_none()


# ------------------------------------------------------------------- process


async def process_webhook_event(
    session: AsyncSession,
    *,
    webhook_event_id: uuid.UUID,
    correlation_id: str | None = None,
) -> WebhookEvent:
    """Process a persisted webhook event (worker / task / verify endpoint).

    Concurrent processors converge: a row already processed/skipped absorbs,
    and IntegrityError forces a rollback + fresh re-resolution (max 3 passes).
    """
    last: WebhookEvent | None = None
    for _ in range(3):
        event = await repository.get_webhook_event(session, webhook_event_id)
        if event is None:
            raise WebhookEventNotFound()
        last = event
        if event.processing_status in (WEBHOOK_PROCESSED, WEBHOOK_SKIPPED):
            return event
        try:
            await _process_once(session, event=event, correlation_id=correlation_id)
            await session.flush()
            return await repository.get_webhook_event(session, webhook_event_id) or last
        except IntegrityError:
            await session.rollback()
    return await repository.get_webhook_event(session, webhook_event_id) or last


async def _process_once(
    session: AsyncSession,
    *,
    event: WebhookEvent,
    correlation_id: str | None,
) -> None:
    meta = dict(event.metadata_ or {})
    intent = await repository.get_payment_intent_by_reference(
        session, event.payment_reference or ""
    )
    if intent is None:
        await _finalize_webhook(
            session,
            event=event,
            target=WEBHOOK_SKIPPED,
            error_code="unknown_reference",
            correlation_id=correlation_id,
        )
        return

    provider_reference = meta.get("provider_reference")
    if provider_reference is None:
        await _finalize_webhook(
            session,
            event=event,
            target=WEBHOOK_SKIPPED,
            error_code="missing_provider_reference",
            correlation_id=correlation_id,
        )
        return

    attempt = await repository.get_attempt_by_provider_reference(
        session, event.provider, provider_reference
    )
    if attempt is None:
        if intent.status == INTENT_SUCCEEDED:
            error_code = "already_succeeded"
        else:
            error_code = "unknown_attempt"
        await _finalize_webhook(
            session,
            event=event,
            target=WEBHOOK_SKIPPED,
            error_code=error_code,
            correlation_id=correlation_id,
        )
        return

    amount_minor = meta.get("amount_minor")
    if amount_minor is not None and int(amount_minor) != intent.amount_minor:
        # Spec §60: controlled mismatch, never a credit.
        _transition_webhook(event, WEBHOOK_FAILED)
        event.error_code = "provider_amount_mismatch"
        await repository.record_payment_audit(
            session,
            action="payment.webhook_amount_mismatch",
            entity_type="webhook_event",
            entity_id=event.id,
            user_id=intent.user_id,
            payment_intent_id=intent.id,
            correlation_id=correlation_id,
            details=f"provider {amount_minor} != intent {intent.amount_minor}",
        )
        await _publish_webhook_failure(
            session,
            event=event,
            error_code="provider_amount_mismatch",
            intent_id=intent.id,
            user_id=intent.user_id,
            reference=intent.reference,
            correlation_id=correlation_id,
        )
        return

    if attempt.status == ATTEMPT_SUCCEEDED:
        await _finalize_webhook(
            session,
            event=event,
            target=WEBHOOK_SKIPPED,
            error_code="already_succeeded",
            correlation_id=correlation_id,
        )
        return

    # A signed webhook is evidence of delivery, not evidence of settlement.
    # Re-query the provider before a financial effect is permitted.  This
    # also independently validates amount, currency, reference and success.
    provider_obj = get_payment_provider(event.provider)
    try:
        verification = await provider_obj.verify_payment(
            provider_reference=attempt.provider_reference,
            amount_minor=intent.amount_minor,
            currency=intent.currency,
        )
        verified_state = verification.verify_against(
            expected_amount_minor=intent.amount_minor,
            expected_currency=intent.currency,
            expected_reference=attempt.provider_reference,
        )
    except ProviderUnavailable:
        # Do not convert an indeterminate provider lookup into a failure.
        # The durable pending event is retried by the worker.
        event.attempt_count += 1
        return
    except (
        ProviderAmountMismatch,
        ProviderCurrencyMismatch,
        ProviderPaymentReferenceMismatch,
        ProviderVerificationFailed,
    ) as exc:
        await _finalize_webhook(
            session,
            event=event,
            target=WEBHOOK_FAILED,
            error_code=exc.code,
            intent_id=intent.id,
            user_id=intent.user_id,
            reference=intent.reference,
            correlation_id=correlation_id,
        )
        return

    # Capture every fact BEFORE finalize (which may roll back this session
    # when absorbing a duplicate ledger posting under concurrency).
    intent_id = intent.id
    user_id = intent.user_id
    intent_ref = intent.reference
    event_id = event.id

    await finalize_successful_payment(
        session,
        intent=intent,
        attempt=attempt,
        state=verified_state,
        correlation_id=correlation_id or event_id.hex,
        actor="webhook",
    )
    await _finalize_webhook(
        session,
        webhook_event_id=event_id,
        target=WEBHOOK_PROCESSED,
        error_code=None,
        intent_id=intent_id,
        user_id=user_id,
        reference=intent_ref,
        correlation_id=correlation_id,
    )


async def _finalize_webhook(
    session: AsyncSession,
    *,
    event: WebhookEvent | None = None,
    webhook_event_id: uuid.UUID | None = None,
    target: str,
    error_code: str | None,
    intent_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    reference: str | None = None,
    correlation_id: str | None = None,
) -> None:
    # Always work from a fresh row: a rollback may have expired the caller's.
    if webhook_event_id is not None:
        fresh = await repository.get_webhook_event(session, webhook_event_id)
    else:
        fresh = event
    if fresh is None:
        return
    if fresh.processing_status in (WEBHOOK_PROCESSED, WEBHOOK_SKIPPED):
        return
    _transition_webhook(fresh, target)
    if error_code:
        fresh.error_code = error_code
    fresh.processed_at = _utcnow()
    # Operator alerting: money-relevant outcomes (failed, or skipped because
    # the reference could not be resolved) emit a payment.webhook_failed.v1
    # event in the same transaction so an ops channel can subscribe/alert.
    if target == WEBHOOK_FAILED or (
        target == WEBHOOK_SKIPPED and error_code in _ALERT_SKIP_CODES
    ):
        await _publish_webhook_failure(
            session,
            event=fresh,
            error_code=error_code or "unknown",
            intent_id=intent_id,
            user_id=user_id,
            reference=reference,
            correlation_id=correlation_id,
        )
    if target == WEBHOOK_PROCESSED:
        await repository.record_payment_audit(
            session,
            action="payment.webhook_processed",
            entity_type="webhook_event",
            entity_id=fresh.id,
            user_id=user_id,
            payment_intent_id=intent_id,
            correlation_id=correlation_id,
            details=f"intended_for={reference}",
        )


# Skips that are money-relevant (the webhook named an intent/attempt the
# system cannot resolve); benign skips like already_succeeded are excluded.
_ALERT_SKIP_CODES = ("unknown_reference", "unknown_attempt", "missing_provider_reference")


async def _publish_webhook_failure(
    session: AsyncSession,
    *,
    event: WebhookEvent,
    error_code: str,
    intent_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    reference: str | None = None,
    correlation_id: str | None = None,
) -> None:
    """Emit the operator-facing alert event for a money-relevant webhook outcome.

    Emitted through the outbox in the same transaction as the failure record,
    so an operator consumer (email/Slack/ops page) can subscribe to
    payment.webhook_failed.v1 instead of only discovering failures in the DB.
    """
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_WEBHOOK_FAILED,
        user_id=user_id,
        source="payments",
        reason=f"webhook {error_code}",
        correlation_id=correlation_id,
        payload={
            "webhook_event_id": str(event.id),
            "provider": event.provider,
            "event_type": event.event_type,
            "payment_reference": event.payment_reference or reference,
            "error_code": error_code,
            "processing_status": event.processing_status,
        },
    )


def _transition_webhook(event: WebhookEvent, target: str) -> None:
    """Apply the webhook state machine to its ``processing_status`` column."""
    current = event.processing_status
    if target not in WEBHOOK_TRANSITIONS.get(current, set()):
        from app.payments.exceptions import IllegalPaymentTransition

        raise IllegalPaymentTransition(current, target)
    event.processing_status = target
