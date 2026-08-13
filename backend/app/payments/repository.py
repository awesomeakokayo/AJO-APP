"""Payment read/reference queries and the audit recorder.

Financial history is append-only: no update/delete helpers exist for payment
records. State changes happen through explicit service methods that validate
transitions.
"""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.payments.exceptions import IllegalPaymentTransition
from app.payments.models import (
    PaymentAttempt,
    PaymentAudit,
    PaymentIntent,
    PaymentMethod,
    PaymentReconciliation,
    ProviderTransaction,
    Refund,
    WebhookEvent,
)


async def get_payment_intent(session: AsyncSession, intent_id: UUID) -> PaymentIntent | None:
    return (
        await session.execute(select(PaymentIntent).where(PaymentIntent.id == intent_id))
    ).scalar_one_or_none()


async def get_payment_intent_by_reference(
    session: AsyncSession, reference: str
) -> PaymentIntent | None:
    return (
        await session.execute(select(PaymentIntent).where(PaymentIntent.reference == reference))
    ).scalar_one_or_none()


async def get_payment_intent_by_idempotency_key(
    session: AsyncSession, key: str
) -> PaymentIntent | None:
    return (
        await session.execute(select(PaymentIntent).where(PaymentIntent.idempotency_key == key))
    ).scalar_one_or_none()


async def list_user_payment_intents(
    session: AsyncSession,
    user_id: UUID,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[PaymentIntent]:
    query = select(PaymentIntent).where(PaymentIntent.user_id == user_id)
    if status:
        query = query.where(PaymentIntent.status == status)
    query = query.order_by(PaymentIntent.created_at.desc()).limit(limit).offset(offset)
    return list((await session.execute(query)).scalars().all())


async def get_payment_attempt(session: AsyncSession, attempt_id: UUID) -> PaymentAttempt | None:
    return (
        await session.execute(select(PaymentAttempt).where(PaymentAttempt.id == attempt_id))
    ).scalar_one_or_none()


async def list_intent_attempts(session: AsyncSession, intent_id: UUID) -> list[PaymentAttempt]:
    return list(
        (
            await session.execute(
                select(PaymentAttempt)
                .where(PaymentAttempt.payment_intent_id == intent_id)
                .order_by(PaymentAttempt.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def get_attempt_by_provider_reference(
    session: AsyncSession, provider: str, provider_reference: str
) -> PaymentAttempt | None:
    return (
        await session.execute(
            select(PaymentAttempt).where(
                PaymentAttempt.provider == provider,
                PaymentAttempt.provider_reference == provider_reference,
            )
        )
    ).scalar_one_or_none()


async def get_payment_method(session: AsyncSession, method_id: UUID) -> PaymentMethod | None:
    return (
        await session.execute(select(PaymentMethod).where(PaymentMethod.id == method_id))
    ).scalar_one_or_none()


async def list_user_payment_methods(session: AsyncSession, user_id: UUID) -> list[PaymentMethod]:
    return list(
        (
            await session.execute(
                select(PaymentMethod)
                .where(PaymentMethod.user_id == user_id)
                .order_by(PaymentMethod.created_at.desc())
            )
        )
        .scalars()
        .all()
    )


async def get_provider_transaction(
    session: AsyncSession, provider: str, provider_reference: str
) -> ProviderTransaction | None:
    return (
        await session.execute(
            select(ProviderTransaction).where(
                ProviderTransaction.provider == provider,
                ProviderTransaction.provider_reference == provider_reference,
            )
        )
    ).scalar_one_or_none()


async def list_provider_transactions(
    session: AsyncSession,
    *,
    provider: str | None = None,
    since: datetime | None = None,
    limit: int = 200,
) -> list[ProviderTransaction]:
    query = select(ProviderTransaction).order_by(ProviderTransaction.paid_at.desc())
    if provider:
        query = query.where(ProviderTransaction.provider == provider)
    if since:
        query = query.where(ProviderTransaction.paid_at >= since)
    query = query.limit(limit)
    return list((await session.execute(query)).scalars().all())


async def get_webhook_event(session: AsyncSession, webhook_id: UUID) -> WebhookEvent | None:
    return (
        await session.execute(select(WebhookEvent).where(WebhookEvent.id == webhook_id))
    ).scalar_one_or_none()


async def get_webhook_event_by_provider_event_id(
    session: AsyncSession, provider: str, provider_event_id: str
) -> WebhookEvent | None:
    return (
        await session.execute(
            select(WebhookEvent).where(
                WebhookEvent.provider == provider,
                WebhookEvent.provider_event_id == provider_event_id,
            )
        )
    ).scalar_one_or_none()


async def get_refund(session: AsyncSession, refund_id: UUID) -> Refund | None:
    return (
        await session.execute(select(Refund).where(Refund.id == refund_id))
    ).scalar_one_or_none()


async def list_intent_refunds(session: AsyncSession, intent_id: UUID) -> list[Refund]:
    return list(
        (
            await session.execute(
                select(Refund)
                .where(Refund.payment_intent_id == intent_id)
                .order_by(Refund.created_at.asc())
            )
        )
        .scalars()
        .all()
    )


async def get_refund_by_provider_reference(
    session: AsyncSession, provider: str, provider_reference: str
) -> Refund | None:
    return (
        await session.execute(
            select(Refund).where(
                Refund.provider == provider,
                Refund.provider_reference == provider_reference,
            )
        )
    ).scalar_one_or_none()


async def get_reconciliation(session: AsyncSession, run_id: UUID) -> PaymentReconciliation | None:
    return (
        await session.execute(
            select(PaymentReconciliation).where(PaymentReconciliation.id == run_id)
        )
    ).scalar_one_or_none()


async def list_reconciliations(
    session: AsyncSession,
    *,
    provider: str | None = None,
    limit: int = 50,
) -> list[PaymentReconciliation]:
    query = select(PaymentReconciliation).order_by(PaymentReconciliation.started_at.desc())
    if provider:
        query = query.where(PaymentReconciliation.provider == provider)
    query = query.limit(limit)
    return list((await session.execute(query)).scalars().all())


# ---------------------------------------------------------------- transitions


def transition(obj: Any, current: str, target: str, transitions: dict[str, set[str]]) -> None:
    """Validate and apply an explicit state-machine transition."""
    allowed = transitions.get(current, set())
    if target not in allowed:
        raise IllegalPaymentTransition(current, target)
    setattr(obj, "status", target)
    setattr(obj, "updated_at", datetime.now(timezone.utc))


# ---------------------------------------------------------------- audit


async def record_payment_audit(
    session: AsyncSession,
    *,
    action: str,
    entity_type: str,
    entity_id: UUID,
    user_id: UUID | None = None,
    actor_user_id: UUID | None = None,
    payment_intent_id: UUID | None = None,
    reason: str | None = None,
    details: str | None = None,
    correlation_id: str | None = None,
) -> PaymentAudit:
    row = PaymentAudit(
        user_id=user_id,
        payment_intent_id=payment_intent_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        reason=reason,
        details=details,
        correlation_id=correlation_id,
    )
    session.add(row)
    return row
