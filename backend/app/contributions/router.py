import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_active_user
from app.auth.models import User
from app.circles import repository as circles_repository
from app.circles.constants import MEMBERSHIP_ROLE_ORGANIZER
from app.contributions import repository
from app.contributions.exceptions import ContributionNotFound, ContributionPenaltyNotFound
from app.contributions.penalties import waive_penalty
from app.contributions.service import create_obligation_payment_intent
from app.core.exceptions import ForbiddenException
from app.db.base import get_session

router = APIRouter(prefix="/contributions", tags=["contributions"])


class WaivePenaltyRequest(BaseModel):
    amount_minor: int | None = Field(default=None, ge=0)
    reason: str | None = None


def _obligation_out(row):
    return {
        "id": str(row.id),
        "circle_id": str(row.circle_id),
        "cycle_id": str(row.cycle_id),
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "status": row.status,
        "due_at": row.due_at.isoformat(),
        "grace_until": row.grace_until.isoformat(),
        "paid_at": row.paid_at.isoformat() if row.paid_at else None,
        "late_at": row.late_at.isoformat() if row.late_at else None,
        "missed_at": row.missed_at.isoformat() if row.missed_at else None,
        "recovered_at": row.recovered_at.isoformat() if row.recovered_at else None,
        "payment_intent_id": str(row.payment_intent_id) if row.payment_intent_id else None,
    }


def _payout_out(row):
    return {
        "id": str(row.id),
        "circle_id": str(row.circle_id),
        "cycle_id": str(row.cycle_id),
        "payout_position": row.payout_position,
        "gross_amount_minor": row.gross_amount_minor,
        "net_amount_minor": row.net_amount_minor,
        "currency": row.currency,
        "status": row.status,
        "eligible_at": row.eligible_at.isoformat() if row.eligible_at else None,
        "initiated_at": row.initiated_at.isoformat() if row.initiated_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
    }


def _penalty_out(row):
    return {
        "id": str(row.id),
        "circle_id": str(row.circle_id),
        "obligation_id": str(row.obligation_id),
        "penalty_type": row.penalty_type,
        "amount_minor": row.amount_minor,
        "status": row.status,
        "remaining_amount_minor": row.remaining_amount_minor,
        "waived_amount_minor": row.waived_amount_minor,
        "applied_at": row.applied_at.isoformat() if row.applied_at else None,
        "waived_at": row.waived_at.isoformat() if row.waived_at else None,
    }


async def _require_membership(session: AsyncSession, circle_id: uuid.UUID, user: User):
    membership = await circles_repository.get_membership(session, circle_id, user.id)
    if membership is None:
        raise ContributionNotFound("Circle or membership not found")
    return membership


async def _require_organizer(session: AsyncSession, circle_id: uuid.UUID, user: User):
    membership = await _require_membership(session, circle_id, user)
    if membership.role != MEMBERSHIP_ROLE_ORGANIZER:
        raise ForbiddenException("Only the organizer can perform this action")
    return membership


@router.get("/me/obligations")
async def my_obligations(
    session: AsyncSession = Depends(get_session), user: User = Depends(require_active_user)
):
    return {
        "obligations": [
            _obligation_out(x) for x in await repository.list_user_obligations(session, user.id)
        ]
    }


@router.get("/me/payouts")
async def my_payouts(
    session: AsyncSession = Depends(get_session), user: User = Depends(require_active_user)
):
    return {
        "payouts": [_payout_out(x) for x in await repository.list_user_payouts(session, user.id)]
    }


@router.get("/circles/{circle_id}/obligations")
async def circle_obligations(
    circle_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    await _require_membership(session, circle_id, user)
    return {
        "obligations": [
            _obligation_out(x) for x in await repository.list_circle_obligations(session, circle_id)
        ]
    }


@router.get("/circles/{circle_id}/payouts")
async def circle_payouts(
    circle_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    await _require_organizer(session, circle_id, user)
    payouts = await repository.list_circle_payouts(session, circle_id)
    result = []
    for payout in payouts:
        row = _payout_out(payout)
        row["allocations"] = [
            {
                "id": str(a.id),
                "obligation_id": str(a.contribution_obligation_id),
                "expected_amount_minor": a.expected_amount_minor,
                "transferred_amount_minor": a.transferred_amount_minor,
                "status": a.status,
                "wallet_transaction_id": (
                    str(a.wallet_transaction_id) if a.wallet_transaction_id else None
                ),
            }
            for a in await repository.list_payout_allocations(session, payout.id)
        ]
        result.append(row)
    return {"payouts": result}


@router.get("/circles/{circle_id}/penalties")
async def circle_penalties(
    circle_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    await _require_organizer(session, circle_id, user)
    return {
        "penalties": [
            _penalty_out(x) for x in await repository.list_circle_penalties(session, circle_id)
        ]
    }


@router.get("/obligations/{obligation_id}/penalties")
async def obligation_penalties(
    obligation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    obligation = await repository.get_obligation(session, obligation_id)
    if obligation is None:
        raise ContributionNotFound("Contribution obligation not found")
    await _require_membership(session, obligation.circle_id, user)
    return {
        "penalties": [
            _penalty_out(x)
            for x in await repository.list_obligation_penalties(session, obligation_id)
        ]
    }


@router.post("/penalties/{penalty_id}/waive", status_code=200)
async def waive_penalty_endpoint(
    penalty_id: uuid.UUID,
    body: WaivePenaltyRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    penalty = await repository.get_penalty(session, penalty_id)
    if penalty is None:
        raise ContributionPenaltyNotFound("Penalty not found")
    await _require_organizer(session, penalty.circle_id, user)
    updated = await waive_penalty(
        session,
        penalty_id=penalty_id,
        actor_user_id=user.id,
        amount_minor=body.amount_minor,
        reason=body.reason,
    )
    return {"penalty": _penalty_out(updated)}


@router.post("/obligations/{obligation_id}/payment-intent", status_code=201)
async def pay_obligation(
    obligation_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    intent, created = await create_obligation_payment_intent(
        session, obligation_id=obligation_id, user_id=user.id
    )
    if intent is None:
        raise ContributionNotFound()
    return {
        "created": created,
        "payment_intent_id": str(intent.id),
        "reference": intent.reference,
        "amount_minor": intent.amount_minor,
        "currency": intent.currency,
    }
