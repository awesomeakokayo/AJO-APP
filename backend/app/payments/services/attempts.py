"""PaymentAttempt service: initialize, verify and (shared) success finalization.

An attempt binds one payment intent to one provider attempt. Money NEVER moves
at initialize time; it moves at verify/finalize time and only through the
wallet bridge (credit_wallet with intent-scoped idempotency), so the wallet
ledger stays the authoritative internal financial state and a provider reply
can never be credited twice.

Finalization is shared by the webhook processor and the user-visible verify
endpoint: both funnel through finalize_successful_payment, which absorbs
replays (attempt already succeeded, ledger replay created=False, provider
transaction duplicate) instead of double-posting.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.payments import events as payment_events
from app.payments import repository
from app.payments.constants import (
    ATTEMPT_CREATED,
    ATTEMPT_FAILED,
    ATTEMPT_PENDING,
    ATTEMPT_PROCESSING,
    ATTEMPT_SUCCEEDED,
    ATTEMPT_TRANSITIONS,
    ATTEMPT_UNKNOWN,
    INTENT_CREATED,
    INTENT_FAILED,
    INTENT_PENDING,
    INTENT_PROCESSING,
    INTENT_SUCCEEDED,
    INTENT_TRANSITIONS,
    INTENT_UNKNOWN,
    PAYABLE_PROVIDERS,
    SUPPORTED_METHODS,
)
from app.payments.exceptions import (
    PaymentAttemptNotFound,
    PaymentInvalidState,
    ProviderAmountMismatch,
    ProviderConfigurationError,
    ProviderCurrencyMismatch,
    ProviderPaymentReferenceMismatch,
    ProviderUnavailable,
    ProviderVerificationFailed,
)
from app.payments.models import PaymentAttempt, PaymentIntent, ProviderTransaction
from app.payments.providers.base import (
    PaymentProvider,
    ProviderTransactionState,
    ProviderVerification,
)
from app.payments.providers.factory import get_payment_provider
from app.payments.services.intents import get_payment_intent_for_user
from app.wallet.service import credit_wallet


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _intent_fundable(intent: PaymentIntent) -> bool:
    return intent.status in (INTENT_CREATED, INTENT_PENDING, INTENT_PROCESSING)


# ------------------------------------------------------------------ initialize


async def initialize_payment_attempt(
    session: AsyncSession,
    *,
    intent_id: uuid.UUID,
    user_id: uuid.UUID,
    provider: str,
    method_type: str,
    metadata: dict | None = None,
    correlation_id: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> tuple[PaymentAttempt, bool]:
    """Create a provider attempt for a fundable intent.

    Idempotent per (provider, provider_reference): an exact provider replay
    returns (existing_attempt, False). The intent moves created -> pending.
    """
    intent = await get_payment_intent_for_user(session, intent_id, user_id)
    if not _intent_fundable(intent):
        raise PaymentInvalidState(
            detail=f"Payment intent is {intent.status}; no new attempt may start"
        )
    if provider not in PAYABLE_PROVIDERS:
        raise ProviderConfigurationError(detail=f"Unsupported payment provider: {provider}")
    if method_type not in SUPPORTED_METHODS:
        raise PaymentInvalidState(detail=f"Unsupported payment method: {method_type}")
    if intent.provider is not None and intent.provider != provider:
        raise PaymentInvalidState(
            detail=f"Intent is bound to provider '{intent.provider}', not '{provider}'"
        )

    provider_obj: PaymentProvider = get_payment_provider(provider)
    init_result = await provider_obj.initialize_payment(
        amount_minor=intent.amount_minor,
        currency=intent.currency,
        reference=intent.reference,
        purpose=intent.purpose,
        method_type=method_type,
        metadata=metadata,
    )

    attempt = PaymentAttempt(
        payment_intent_id=intent.id,
        provider=provider,
        provider_reference=init_result.provider_reference,
        method_type=method_type,
        status=ATTEMPT_CREATED,
        amount_minor=intent.amount_minor,
        currency=intent.currency,
        request_metadata=init_result.request_metadata,
        response_metadata=init_result.client_payload,
        started_at=_utcnow(),
    )
    session.add(attempt)
    try:
        await session.flush()
    except IntegrityError:
        # Concurrent duplicate (provider, provider_reference): absorb replay.
        await session.rollback()
        winner = await repository.get_attempt_by_provider_reference(
            session, provider, init_result.provider_reference
        )
        if winner is not None:
            return winner, False
        raise

    repository.transition(attempt, ATTEMPT_CREATED, ATTEMPT_PENDING, ATTEMPT_TRANSITIONS)
    if intent.status != INTENT_PENDING:
        repository.transition(intent, intent.status, INTENT_PENDING, INTENT_TRANSITIONS)

    await repository.record_payment_audit(
        session,
        action="payment.attempt_created",
        entity_type="payment_attempt",
        entity_id=attempt.id,
        user_id=user_id,
        actor_user_id=actor_user_id or user_id,
        payment_intent_id=intent.id,
        correlation_id=correlation_id,
        details=f"provider={provider} method={method_type} ref={attempt.provider_reference}",
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_ATTEMPT_CREATED,
        user_id=user_id,
        source="payments",
        reason="payment attempt initialized",
        correlation_id=correlation_id,
        payload=payment_events.payment_payload(
            payment_intent_id=intent.id,
            payment_attempt_id=attempt.id,
            user_id=user_id,
            wallet_id=intent.wallet_id,
            provider=provider,
            provider_reference=attempt.provider_reference,
            amount_minor=intent.amount_minor,
            currency=intent.currency,
            correlation_id=correlation_id,
            status=ATTEMPT_PENDING,
        ),
    )
    return attempt, True


# ------------------------------------------------------------------- finalize


async def finalize_successful_payment(
    session: AsyncSession,
    *,
    intent: PaymentIntent,
    attempt: PaymentAttempt,
    state: ProviderTransactionState,
    correlation_id: str | None = None,
    actor: str = "system",
) -> PaymentAttempt:
    """Credit the wallet for a verified provider success (single source of truth).

    Replay-safe: an attempt already succeeded, a provider transaction record
    already present, or a ledger replay (created=False) all absorb silently —
    exactly one ledger transaction and one financial effect ever exist.
    """
    if attempt.status == ATTEMPT_SUCCEEDED:
        await repository.record_payment_audit(
            session,
            action="payment.duplicate_absorbed",
            entity_type="payment_attempt",
            entity_id=attempt.id,
            user_id=intent.user_id,
            payment_intent_id=intent.id,
            correlation_id=correlation_id,
            details="attempt already succeeded; replay absorbed",
        )
        return attempt

    # Confirm no sibling attempt already collected this intent's money.
    for sibling in await repository.list_intent_attempts(session, intent.id):
        if sibling.status == ATTEMPT_SUCCEEDED and sibling.id != attempt.id:
            await repository.record_payment_audit(
                session,
                action="payment.duplicate_absorbed",
                entity_type="payment_attempt",
                entity_id=attempt.id,
                user_id=intent.user_id,
                payment_intent_id=intent.id,
                correlation_id=correlation_id,
                details="a sibling attempt already succeeded; replay absorbed",
            )
            return attempt

    amount = state.amount_minor if state.amount_minor is not None else intent.amount_minor
    currency = state.currency or intent.currency
    paid_at = state.paid_at or _utcnow()

    attempt_id = attempt.id
    provider_txn = ProviderTransaction(
        payment_attempt_id=attempt.id,
        provider=attempt.provider,
        provider_reference=attempt.provider_reference,
        status=state.status,
        amount_minor=amount,
        currency=currency,
        paid_at=paid_at,
        metadata_={**(state.metadata or {}), "correlation_id": correlation_id},
    )
    session.add(provider_txn)
    try:
        await session.flush()
    except IntegrityError:
        # Provider reference already mirrored (concurrent finalize): absorb.
        await session.rollback()
        # The rollback detaches the pre-flush ORM instances. Re-resolve the
        # winner instead of touching stale attributes or creating a new audit
        # record that could obscure the original successful posting.
        return await repository.get_payment_attempt(session, attempt_id) or attempt

    # Attempt state machine: processing -> succeeded (pending -> processing first).
    if attempt.status == ATTEMPT_PENDING:
        repository.transition(attempt, ATTEMPT_PENDING, ATTEMPT_PROCESSING, ATTEMPT_TRANSITIONS)
    if attempt.status == ATTEMPT_PROCESSING:
        repository.transition(attempt, ATTEMPT_PROCESSING, ATTEMPT_SUCCEEDED, ATTEMPT_TRANSITIONS)
    attempt.completed_at = _utcnow()

    if intent.status == INTENT_PENDING:
        repository.transition(intent, INTENT_PENDING, INTENT_PROCESSING, INTENT_TRANSITIONS)
    repository.transition(intent, INTENT_PROCESSING, INTENT_SUCCEEDED, INTENT_TRANSITIONS)
    intent.provider = attempt.provider
    intent.succeeded_at = _utcnow()

    # Wallet bridge: ledger is authoritative; replay postings are absorbed.
    txn, created = await credit_wallet(
        session,
        user_id=intent.user_id,
        amount_kobo=amount,
        currency=currency,
        reference_type="payment_intent",
        reference_id=intent.id,
        description=f"Wallet funding {intent.reference}",
        correlation_id=correlation_id,
        idempotency_key=f"payment:{intent.id}:fund",
        created_by=intent.user_id,
        metadata={"payment_intent_id": str(intent.id), "provider": attempt.provider},
    )

    await repository.record_payment_audit(
        session,
        action="payment.succeeded",
        entity_type="payment_intent",
        entity_id=intent.id,
        user_id=intent.user_id,
        payment_intent_id=intent.id,
        correlation_id=correlation_id,
        details=(
            f"amount={amount} {currency} provider={attempt.provider} "
            f"ledger_txn={txn.id} ledger_created={created}"
        ),
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_SUCCEEDED,
        user_id=intent.user_id,
        actor=actor,
        source="payments",
        reason="payment succeeded",
        correlation_id=correlation_id,
        payload=payment_events.payment_payload(
            payment_id=txn.id,
            payment_intent_id=intent.id,
            payment_attempt_id=attempt.id,
            user_id=intent.user_id,
            wallet_id=intent.wallet_id,
            provider=attempt.provider,
            provider_reference=attempt.provider_reference,
            amount_minor=amount,
            currency=currency,
            correlation_id=correlation_id,
            status=INTENT_SUCCEEDED,
        ),
    )
    return attempt


# -------------------------------------------------------------------- verify


async def verify_payment_attempt(
    session: AsyncSession,
    *,
    attempt_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    correlation_id: str | None = None,
) -> tuple[PaymentAttempt, str, ProviderVerification | None]:
    """Ask the provider to verify an attempt and drive the outcome state.

    Outcomes (per spec §60-61):
      * success  -> finalize (wallet credit) and return ('succeeded', ...)
      * mismatch -> controlled failed state, never a credit; raises the mismatch
      * timeout  -> 'unknown', NEVER 'failed' (a late success may still land)
    """
    attempt = await repository.get_payment_attempt(session, attempt_id)
    if attempt is None:
        raise PaymentAttemptNotFound()
    intent = await repository.get_payment_intent(session, attempt.payment_intent_id)
    if intent is None:
        raise PaymentAttemptNotFound(detail="Payment attempt has no live intent")
    if user_id is not None and intent.user_id != user_id:
        raise PaymentAttemptNotFound()

    if attempt.status in (ATTEMPT_SUCCEEDED, ATTEMPT_FAILED, ATTEMPT_UNKNOWN):
        return attempt, attempt.status, None

    provider_obj: PaymentProvider = get_payment_provider(attempt.provider)
    try:
        verification = await provider_obj.verify_payment(
            provider_reference=attempt.provider_reference,
            amount_minor=intent.amount_minor,
            currency=intent.currency,
        )
    except ProviderUnavailable:
        # Timeout / unreachable: indeterminate, never a terminal failure.
        repository.transition(attempt, attempt.status, ATTEMPT_UNKNOWN, ATTEMPT_TRANSITIONS)
        repository.transition(intent, intent.status, INTENT_UNKNOWN, INTENT_TRANSITIONS)
        await repository.record_payment_audit(
            session,
            action="payment.unknown",
            entity_type="payment_attempt",
            entity_id=attempt.id,
            user_id=intent.user_id,
            payment_intent_id=intent.id,
            correlation_id=correlation_id,
            details="provider unavailable during verification; state kept unknown",
        )
        await payment_events.publish_payment_event(
            session,
            payment_events.EVENT_PROCESSING,
            user_id=intent.user_id,
            actor="system",
            source="payments",
            reason="verification indeterminate; awaiting provider",
            correlation_id=correlation_id,
            payload=payment_events.payment_payload(
                payment_intent_id=intent.id,
                payment_attempt_id=attempt.id,
                user_id=intent.user_id,
                provider=attempt.provider,
                provider_reference=attempt.provider_reference,
                amount_minor=intent.amount_minor,
                currency=intent.currency,
                correlation_id=correlation_id,
                status=INTENT_UNKNOWN,
            ),
        )
        return attempt, ATTEMPT_UNKNOWN, None

    try:
        state = verification.verify_against(
            expected_amount_minor=intent.amount_minor,
            expected_currency=intent.currency,
            expected_reference=attempt.provider_reference,
        )
    except (
        ProviderAmountMismatch,
        ProviderCurrencyMismatch,
        ProviderPaymentReferenceMismatch,
        ProviderVerificationFailed,
    ) as exc:
        # Controlled mismatch state: record the failure, never credit.
        repository.transition(attempt, attempt.status, ATTEMPT_FAILED, ATTEMPT_TRANSITIONS)
        attempt.error_code = exc.code
        attempt.error_message = getattr(exc, "detail", None)
        repository.transition(intent, intent.status, INTENT_FAILED, INTENT_TRANSITIONS)
        intent.failed_at = _utcnow()
        await repository.record_payment_audit(
            session,
            action="payment.failed",
            entity_type="payment_attempt",
            entity_id=attempt.id,
            user_id=intent.user_id,
            payment_intent_id=intent.id,
            correlation_id=correlation_id,
            details=f"{exc.code}: {exc.detail}",
        )
        await payment_events.publish_payment_event(
            session,
            payment_events.EVENT_FAILED,
            user_id=intent.user_id,
            actor="system",
            source="payments",
            reason="provider verification mismatch",
            correlation_id=correlation_id,
            payload=payment_events.payment_payload(
                payment_intent_id=intent.id,
                payment_attempt_id=attempt.id,
                user_id=intent.user_id,
                provider=attempt.provider,
                provider_reference=attempt.provider_reference,
                amount_minor=intent.amount_minor,
                currency=intent.currency,
                correlation_id=correlation_id,
                status=INTENT_FAILED,
            ),
        )
        raise exc

    await finalize_successful_payment(
        session, intent=intent, attempt=attempt, state=state, correlation_id=correlation_id
    )
    return attempt, ATTEMPT_SUCCEEDED, verification
