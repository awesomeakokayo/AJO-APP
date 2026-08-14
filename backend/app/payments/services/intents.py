"""PaymentIntent service: creation (idempotent), read, cancel, expire.

An intent is the business intention to collect money — it is not money and it
never touches the ledger. Financial movement happens only after provider
verification (see services.attempts and services.webhooks).
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.payments import events as payment_events
from app.payments.constants import (
    INTENT_CANCELLED,
    INTENT_CREATED,
    INTENT_EXPIRED,
    INTENT_DEFAULT_TTL,
    INTENT_PENDING,
    INTENT_PROCESSING,
    INTENT_TRANSITIONS,
    MAX_INTENT_AMOUNT,
    PAYMENT_PURPOSES,
)
from app.payments.exceptions import (
    DuplicatePaymentReference,
    PaymentIdempotencyConflict,
    PaymentIntentNotFound,
    PaymentInvalidState,
)
from app.payments import repository
from app.payments.models import PaymentIntent
from app.wallet.repository import get_default_wallet, require_active_wallet
from app.wallet.service import create_wallet


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def generate_payment_reference() -> str:
    return f"ajp_{uuid.uuid4().hex}"


def validate_purpose(purpose: str) -> None:
    if purpose not in PAYMENT_PURPOSES:
        raise PaymentInvalidState(detail=f"Unsupported payment purpose: {purpose}")


def _validate_amount(amount_minor: int, currency: str) -> None:
    if not isinstance(amount_minor, int) or isinstance(amount_minor, bool) or amount_minor < 1:
        raise PaymentInvalidState(detail="Amount must be a positive integer of minor units")
    if amount_minor > MAX_INTENT_AMOUNT:
        raise PaymentInvalidState(detail="Amount exceeds the per-transaction ceiling")
    if currency != currency.upper() or len(currency) != 3:
        raise PaymentInvalidState(detail="Currency must be an uppercase 3-letter code")


# Purposes whose successful payment lands in the member's wallet. For these,
# the default wallet is materialized up-front (create-on-demand), so a member
# without a wallet can never pay and then fail to receive the credit (the
# historical C2 failure: verify returned 404 "Wallet not found" after the
# provider had already confirmed the payment).
_WALLET_BACKED_PURPOSES: frozenset[str] = frozenset(("wallet_funding", "circle_contribution"))


async def _resolve_wallet(
    session: AsyncSession,
    user_id: uuid.UUID,
    currency: str,
    *,
    purpose: str,
) -> uuid.UUID | None:
    if purpose not in _WALLET_BACKED_PURPOSES:
        return None
    wallet = await get_default_wallet(session, user_id, currency)
    if wallet is None:
        # The wallet context already supports create-on-demand; keep the
        # intent valid by materializing the default wallet now.
        wallet, _ = await create_wallet(session, user_id, currency=currency)
        await session.flush()
    await require_active_wallet(session, wallet.id)
    return wallet.id


async def create_payment_intent(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    amount_minor: int,
    currency: str,
    purpose: str,
    idempotency_key: str | None = None,
    reference: str | None = None,
    provider: str | None = None,
    metadata: dict[str, Any] | None = None,
    correlation_id: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> tuple[PaymentIntent, bool]:
    """Create a payment intent. Idempotent by idempotency_key:
    an exact replay returns (existing, False); a different payload with the
    same key raises PaymentIdempotencyConflict.
    """
    validate_purpose(purpose)
    _validate_amount(amount_minor, currency)

    if idempotency_key:
        existing = await repository.get_payment_intent_by_idempotency_key(session, idempotency_key)
        if existing is not None:
            if (
                existing.user_id == user_id
                and existing.amount_minor == amount_minor
                and existing.currency == currency
                and existing.purpose == purpose
            ):
                return existing, False
            raise PaymentIdempotencyConflict()

    if reference:
        existing_ref = await repository.get_payment_intent_by_reference(session, reference)
        if existing_ref is not None:
            raise DuplicatePaymentReference()

    wallet_id = await _resolve_wallet(session, user_id, currency, purpose=purpose)

    intent = PaymentIntent(
        user_id=user_id,
        wallet_id=wallet_id,
        amount_minor=amount_minor,
        currency=currency.upper(),
        purpose=purpose,
        reference=reference or generate_payment_reference(),
        status=INTENT_CREATED,
        idempotency_key=idempotency_key,
        provider=provider,
        metadata_=metadata or {},
        expires_at=_utcnow() + INTENT_DEFAULT_TTL
        if settings.payment_intent_ttl_hours > 0
        else None,
    )
    session.add(intent)
    try:
        await session.flush()
    except Exception:
        # Concurrent duplicate idempotency key: absorb and re-resolve.
        if idempotency_key:
            await session.rollback()
            winner = await repository.get_payment_intent_by_idempotency_key(
                session, idempotency_key
            )
            if winner is not None:
                return winner, False
        raise

    await repository.record_payment_audit(
        session,
        action="payment.intent_created",
        entity_type="payment_intent",
        entity_id=intent.id,
        user_id=user_id,
        actor_user_id=actor_user_id or user_id,
        payment_intent_id=intent.id,
        correlation_id=correlation_id,
        details=f"amount={amount_minor} {currency} purpose={purpose}",
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_INTENT_CREATED,
        user_id=user_id,
        reason="payment intent created",
        correlation_id=correlation_id,
        payload=payment_events.payment_payload(
            payment_intent_id=intent.id,
            user_id=user_id,
            wallet_id=wallet_id,
            provider=provider,
            amount_minor=amount_minor,
            currency=currency,
            correlation_id=correlation_id,
            status=INTENT_CREATED,
        ),
    )
    return intent, True


async def get_payment_intent_for_user(
    session: AsyncSession, intent_id: uuid.UUID, user_id: uuid.UUID
) -> PaymentIntent:
    """Ownership-scoped read: a user may only ever see their own intents."""
    intent = await repository.get_payment_intent(session, intent_id)
    if intent is None or intent.user_id != user_id:
        raise PaymentIntentNotFound()
    return intent


async def cancel_payment_intent(
    session: AsyncSession,
    *,
    intent_id: uuid.UUID,
    user_id: uuid.UUID,
    reason: str | None = None,
    correlation_id: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> PaymentIntent:
    intent = await get_payment_intent_for_user(session, intent_id, user_id)
    repository.transition(intent, intent.status, INTENT_CANCELLED, INTENT_TRANSITIONS)
    await repository.record_payment_audit(
        session,
        action="payment.cancelled",
        entity_type="payment_intent",
        entity_id=intent.id,
        user_id=user_id,
        actor_user_id=actor_user_id or user_id,
        payment_intent_id=intent.id,
        reason=reason,
        correlation_id=correlation_id,
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_CANCELLED,
        user_id=user_id,
        reason=reason or "cancelled",
        correlation_id=correlation_id,
        payload=payment_events.payment_payload(
            payment_intent_id=intent.id,
            user_id=user_id,
            wallet_id=intent.wallet_id,
            amount_minor=intent.amount_minor,
            currency=intent.currency,
            correlation_id=correlation_id,
            status=INTENT_CANCELLED,
        ),
    )
    return intent


async def expire_payment_intent(
    session: AsyncSession,
    *,
    intent_id: uuid.UUID,
    now: datetime | None = None,
) -> PaymentIntent | None:
    """Expire an intent past its TTL. Returns None when already terminal."""
    intent = await repository.get_payment_intent(session, intent_id)
    if intent is None:
        return None
    if intent.status not in (INTENT_CREATED, INTENT_PENDING, INTENT_PROCESSING):
        return intent
    # The intent may have been updated out-of-band (e.g. a raw expires_at
    # change in tests or a concurrent worker); reload from the DB so a stale
    # identity-map snapshot can never keep an expired intent alive.
    await session.refresh(intent)
    if intent.expires_at and intent.expires_at > (now or _utcnow()):
        return intent
    repository.transition(intent, intent.status, INTENT_EXPIRED, INTENT_TRANSITIONS)
    await repository.record_payment_audit(
        session,
        action="payment.expired",
        entity_type="payment_intent",
        entity_id=intent.id,
        user_id=intent.user_id,
        payment_intent_id=intent.id,
        details=f"expired at {intent.expires_at.isoformat() if intent.expires_at else 'no-ttl'}",
    )
    await payment_events.publish_payment_event(
        session,
        payment_events.EVENT_EXPIRED,
        user_id=intent.user_id,
        reason="intent expired",
        payload=payment_events.payment_payload(
            payment_intent_id=intent.id,
            user_id=intent.user_id,
            wallet_id=intent.wallet_id,
            amount_minor=intent.amount_minor,
            currency=intent.currency,
            status=INTENT_EXPIRED,
        ),
    )
    return intent


async def expire_due_intents(
    session: AsyncSession, now: datetime | None = None
) -> list[PaymentIntent]:
    """Expire every intent past its TTL (Celery task target)."""
    cutoff = now or _utcnow()
    rows = await session.execute(
        select(PaymentIntent).where(
            PaymentIntent.status.in_((INTENT_CREATED, INTENT_PENDING, INTENT_PROCESSING)),
            PaymentIntent.expires_at.is_not(None),
            PaymentIntent.expires_at < cutoff,
        )
    )
    expired: list[PaymentIntent] = []
    for intent in rows.scalars().all():
        await expire_payment_intent(session, intent_id=intent.id, now=cutoff)
        expired.append(intent)
    return expired


def _intent_is_fundable(intent: PaymentIntent) -> bool:
    """An intent whose money may still be collected."""
    return intent.status in (INTENT_CREATED, INTENT_PENDING, INTENT_PROCESSING)
