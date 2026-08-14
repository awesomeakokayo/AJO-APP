"""Public payments API.

Surface rules:
  * money NEVER moves on intent/attempt creation — only the verify and webhook
    paths touch the ledger, always through the wallet bridge
  * every financial effect is committed exactly once (idempotency keys + replay
    absorption in the services); commits happen only at the router boundary
  * webhook ingestion is unauthenticated BY DESIGN (providers cannot send
    bearer tokens) — signature verification is the credential, delivery is
    IP-rate-limited, and no PII ever appears in responses
  * refund confirmation and reconciliation runs are operationally sensitive:
    they require an authenticated admin (Role model); audit rows carry the actor
"""

import uuid

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_active_user, require_admin_role
from app.auth.models import User
from app.core.rate_limit import rate_limiter
from app.db.base import get_session
from app.payments import repository
from app.payments.services.attempts import initialize_payment_attempt, verify_payment_attempt
from app.payments.services.intents import (
    cancel_payment_intent,
    create_payment_intent,
    get_payment_intent_for_user,
)
from app.payments.services.reconciliation import run_reconciliation
from app.payments.services.refunds import confirm_refund, request_refund
from app.payments.services.webhooks import process_webhook_event, receive_webhook

router = APIRouter(prefix="/payments", tags=["payments"])


# ------------------------------------------------------------------ schemas


class IntentCreateRequest(BaseModel):
    amount_minor: int = Field(gt=0, description="Amount in minor units (e.g. kobo)")
    currency: str = Field(default="NGN", min_length=3, max_length=3)
    purpose: str = Field(default="wallet_funding")
    idempotency_key: str | None = Field(default=None, max_length=255)
    reference: str | None = Field(default=None, max_length=100)
    provider: str | None = Field(default=None, max_length=60)
    metadata: dict = Field(default_factory=dict)


class AttemptCreateRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=60)
    method_type: str = Field(default="card")
    metadata: dict = Field(default_factory=dict)


class RefundRequest(BaseModel):
    intent_id: uuid.UUID
    amount_minor: int | None = Field(default=None, gt=0)
    reason: str | None = Field(default=None, max_length=500)


# -------------------------------------------------------------- serializers


def _intent_out(intent) -> dict:
    return {
        "id": str(intent.id),
        "user_id": str(intent.user_id) if intent.user_id else None,
        "wallet_id": str(intent.wallet_id) if intent.wallet_id else None,
        "amount_minor": intent.amount_minor,
        "currency": intent.currency,
        "purpose": intent.purpose,
        "reference": intent.reference,
        "status": intent.status,
        "provider": intent.provider,
        "expires_at": intent.expires_at.isoformat() if intent.expires_at else None,
        "created_at": intent.created_at.isoformat(),
        "updated_at": intent.updated_at.isoformat(),
        "succeeded_at": intent.succeeded_at.isoformat() if intent.succeeded_at else None,
    }


def _attempt_out(attempt) -> dict:
    return {
        "id": str(attempt.id),
        "payment_intent_id": str(attempt.payment_intent_id),
        "provider": attempt.provider,
        "provider_reference": attempt.provider_reference,
        "method_type": attempt.method_type.name
        if hasattr(attempt.method_type, "name")
        else attempt.method_type,
        "status": attempt.status,
        "amount_minor": attempt.amount_minor,
        "currency": attempt.currency,
        "error_code": attempt.error_code,
        "client_payload": attempt.response_metadata,
        "created_at": attempt.created_at.isoformat(),
        "started_at": attempt.started_at.isoformat() if attempt.started_at else None,
        "completed_at": attempt.completed_at.isoformat() if attempt.completed_at else None,
    }


def _refund_out(refund) -> dict:
    return {
        "id": str(refund.id),
        "payment_intent_id": str(refund.payment_intent_id),
        "provider": refund.provider,
        "provider_reference": refund.provider_reference,
        "amount_minor": refund.amount_minor,
        "currency": refund.currency,
        "status": refund.status,
        "reason": refund.reason,
        "ledger_transaction_id": (
            str(refund.ledger_transaction_id) if refund.ledger_transaction_id else None
        ),
        "created_at": refund.created_at.isoformat(),
        "completed_at": refund.completed_at.isoformat() if refund.completed_at else None,
    }


# ------------------------------------------------------------------- intents


@router.post("/intents", status_code=201)
async def create_intent(
    body: IntentCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    intent, created = await create_payment_intent(
        session,
        user_id=user.id,
        amount_minor=body.amount_minor,
        currency=body.currency.upper(),
        purpose=body.purpose,
        idempotency_key=body.idempotency_key,
        reference=body.reference,
        provider=body.provider,
        metadata=body.metadata,
        actor_user_id=user.id,
    )
    await session.commit()
    return {"created": created, "intent": _intent_out(intent)}


@router.get("/intents/{intent_id}")
async def get_intent(
    intent_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    intent = await get_payment_intent_for_user(session, intent_id, user.id)
    return {"intent": _intent_out(intent)}


@router.get("/me")
async def list_my_intents(
    status: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    intents = await repository.list_user_payment_intents(
        session, user.id, status=status, limit=limit, offset=offset
    )
    return {"intents": [_intent_out(i) for i in intents]}


@router.post("/intents/{intent_id}/cancel")
async def cancel_intent(
    intent_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    intent = await cancel_payment_intent(
        session, intent_id=intent_id, user_id=user.id, actor_user_id=user.id
    )
    await session.commit()
    return {"intent": _intent_out(intent)}


# ------------------------------------------------------------------ attempts


@router.post("/intents/{intent_id}/attempts", status_code=201)
async def create_attempt(
    intent_id: uuid.UUID,
    body: AttemptCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    attempt, created = await initialize_payment_attempt(
        session,
        intent_id=intent_id,
        user_id=user.id,
        provider=body.provider,
        method_type=body.method_type,
        metadata=body.metadata,
        actor_user_id=user.id,
    )
    await session.commit()
    return {"created": created, "attempt": _attempt_out(attempt)}


@router.post("/attempts/{attempt_id}/verify")
async def verify_attempt(
    attempt_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    attempt, status, _ = await verify_payment_attempt(
        session, attempt_id=attempt_id, user_id=user.id
    )
    await session.commit()
    return {"attempt": _attempt_out(attempt), "status": status}


# ------------------------------------------------------------------ webhooks


@router.post("/webhooks/{provider}")
async def ingest_webhook(
    provider: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    ip = request.client.host if request.client else "unknown"
    await rate_limiter.check_ip(ip, "payment_webhook")
    raw_body = await request.body()
    headers = {key.lower(): value for key, value in request.headers.items()}

    event, outcome = await receive_webhook(
        session, provider=provider, headers=headers, raw_body=raw_body
    )
    if outcome == "new":
        event = await process_webhook_event(session, webhook_event_id=event.id)
    await session.commit()
    return {
        "outcome": outcome,
        "webhook_event_id": str(event.id),
        "processing_status": event.processing_status,
        "payment_intent_id": str(event.payment_reference) if event.payment_reference else None,
    }


# ------------------------------------------------------------------- refunds


@router.post("/refunds", status_code=201)
async def create_refund(
    body: RefundRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    refund, created = await request_refund(
        session,
        user_id=user.id,
        intent_id=body.intent_id,
        amount_minor=body.amount_minor,
        reason=body.reason,
        actor_user_id=user.id,
    )
    await session.commit()
    return {"created": created, "refund": _refund_out(refund)}


@router.post("/refunds/{refund_id}/confirm")
async def confirm_refund_endpoint(
    refund_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    refund = await confirm_refund(session, refund_id=refund_id, actor_user_id=admin.id)
    await session.commit()
    return {"refund": _refund_out(refund)}


@router.get("/refunds/{refund_id}")
async def get_refund(
    refund_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    refund = await repository.get_refund(session, refund_id)
    if refund is None or refund.payment_intent_id is None:
        from app.payments.exceptions import RefundNotFound

        raise RefundNotFound()
    intent = await repository.get_payment_intent(session, refund.payment_intent_id)
    if intent is None or intent.user_id != user.id:
        from app.payments.exceptions import RefundNotFound

        raise RefundNotFound()
    return {"refund": _refund_out(refund)}


@router.get("/intents/{intent_id}/refunds")
async def list_intent_refunds(
    intent_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    intent = await get_payment_intent_for_user(session, intent_id, user.id)
    refunds = await repository.list_intent_refunds(session, intent.id)
    return {"refunds": [_refund_out(r) for r in refunds]}


# ------------------------------------------------------------- reconciliation


@router.post("/reconciliation/run", status_code=201)
async def trigger_reconciliation(
    provider: str | None = Query(default=None, max_length=60),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    run = await run_reconciliation(session, provider=provider, correlation_id=str(uuid.uuid4()))
    await session.commit()
    return {
        "run_id": str(run.id),
        "status": run.status,
        "provider": run.provider,
        "findings": run.findings,
        "summary": run.summary,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


@router.get("/reconciliation")
async def list_reconciliations(
    provider: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    runs = await repository.list_reconciliations(session, provider=provider, limit=limit)
    return {
        "runs": [
            {
                "run_id": str(run.id),
                "provider": run.provider,
                "scope": run.scope,
                "status": run.status,
                "findings": len(run.findings or []),
                "summary": run.summary,
                "started_at": run.started_at.isoformat(),
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            }
            for run in runs
        ]
    }
