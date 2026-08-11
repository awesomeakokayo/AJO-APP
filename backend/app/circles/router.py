"""Circles API (JSON over the service layer).

Every endpoint resolves the requested entity (404 on miss) then delegates to
app.circles.service. Business rules, events and audit all live in the service;
the router stays as thin as possible.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.circles import repository as repo
from app.circles import service as svc
from app.circles.exceptions import (
    BadRequestException as CirclesBadRequest,
)
from app.circles.exceptions import (
    CircleNotFound,
    JoinRequestNotFound,
    NotOrganizer,
)
from app.circles.models import Circle, CircleActivity, CircleAudit
from app.circles.schemas import (
    ActivityResponse,
    AuditResponse,
    CircleCreateRequest,
    CircleDetailResponse,
    CircleEditRequest,
    CircleResponse,
    ExitRequestCreate,
    InvitationGenerateRequest,
    InvitationResponse,
    JoinDecisionRequest,
    JoinRequestCreate,
    JoinRequestResponse,
    MembershipResponse,
    MessageResponse,
    RulesAcceptRequest,
    RulesResponse,
    ScheduleResponse,
)
from app.db.base import get_session

router = APIRouter(prefix="/circles", tags=["circles"])


async def _get_circle_or_404(session: AsyncSession, circle_id: uuid.UUID) -> Circle:
    circle = await repo.get_circle(session, circle_id)
    if circle is None:
        raise CircleNotFound()
    return circle


async def _get_join_request_or_404(
    session: AsyncSession, join_request_id: uuid.UUID, circle_id: uuid.UUID
):
    join_request = await repo.get_join_request(session, join_request_id)
    if join_request is None or join_request.circle_id != circle_id:
        raise JoinRequestNotFound()
    return join_request


# --------------------------------------------------------------- create & read


@router.post("", response_model=CircleResponse, status_code=201)
async def create_circle(
    request: CircleCreateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await svc.create_circle(session, user, request)


@router.get("/me/memberships", response_model=list[MembershipResponse])
async def my_memberships(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    rows = await repo.list_my_memberships(session, user.id)
    return [MembershipResponse.model_validate(r) for r in rows]


@router.get("/{circle_id}", response_model=CircleDetailResponse)
async def get_circle(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    memberships = await repo.get_memberships(session, circle.id)
    rules = await repo.get_rules(session, circle.id, version=circle.rules_version)
    join_requests = await repo.list_join_requests(session, circle.id)
    circle_data = CircleResponse.model_validate(circle).model_dump()
    return CircleDetailResponse(
        **circle_data,
        memberships=[MembershipResponse.model_validate(m) for m in memberships],
        rules=RulesResponse.model_validate(rules) if rules else None,
        pending_join_requests=[
            JoinRequestResponse.model_validate(j)
            for j in join_requests
            if j.status not in ("approved", "rejected")
        ],
    )


@router.get("/{circle_id}/join-requests", response_model=list[JoinRequestResponse])
async def list_join_requests(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    if user.id != circle.organizer_id:
        raise NotOrganizer()
    return await repo.list_join_requests(session, circle.id)


# -------------------------------------------------------------- edit & lifecycle


@router.patch("/{circle_id}", response_model=CircleResponse)
async def edit_circle(
    circle_id: uuid.UUID,
    request: CircleEditRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.edit_circle(session, user, circle, request)


@router.post("/{circle_id}/start-forming", response_model=CircleResponse)
async def start_forming(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.start_forming(session, user, circle)


@router.post("/{circle_id}/mark-ready", response_model=CircleResponse)
async def mark_ready(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.mark_ready(session, user, circle)


@router.post("/{circle_id}/activate", response_model=CircleResponse)
async def activate_circle(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.activate_circle(session, user, circle)


@router.post("/{circle_id}/complete", response_model=CircleResponse)
async def complete_circle(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.complete_circle(session, user, circle)


@router.post("/{circle_id}/archive", response_model=CircleResponse)
async def archive_circle(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.archive_circle(session, user, circle)


@router.post("/{circle_id}/cancel", response_model=CircleResponse)
async def cancel_circle(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.cancel_circle(session, user, circle)


# ---------------------------------------------------------------- invitations


@router.post("/{circle_id}/invitations", response_model=InvitationResponse, status_code=201)
async def generate_invitation(
    circle_id: uuid.UUID,
    request: InvitationGenerateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.generate_invitation(session, user, circle, request)


@router.post("/invite/{code}/redeem", response_model=MessageResponse)
async def redeem_invitation_code(
    code: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    invitation, membership = await svc.redeem_invitation(session, user, code)
    return MessageResponse(
        detail="Invite accepted; awaiting organizer review",
        circle_id=invitation.circle_id,
        membership_id=membership.id,
        invitation_id=invitation.id,
    )


# ------------------------------------------------------------- join requests


@router.post("/{circle_id}/join", response_model=JoinRequestResponse, status_code=201)
async def request_join(
    circle_id: uuid.UUID,
    request: JoinRequestCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.request_join(session, user, circle, request)


@router.post(
    "/{circle_id}/join-requests/{join_request_id}/decide", response_model=JoinRequestResponse
)
async def decide_join_request(
    circle_id: uuid.UUID,
    join_request_id: uuid.UUID,
    request: JoinDecisionRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    join_request = await _get_join_request_or_404(session, join_request_id, circle.id)
    return await svc.decide_join_request(session, user, join_request, request)


@router.post("/{circle_id}/accept-rules", response_model=MembershipResponse)
async def accept_rules(
    circle_id: uuid.UUID,
    request: RulesAcceptRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await svc.accept_rules(session, user, circle, request)


# --------------------------------------------------------------------- members


@router.get("/{circle_id}/members", response_model=list[MembershipResponse])
async def list_members(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await repo.get_memberships(session, circle.id)


@router.delete("/{circle_id}/members/{member_id}", response_model=MessageResponse)
async def remove_member(
    circle_id: uuid.UUID,
    member_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    await svc.remove_member(session, user, circle, member_id)
    return MessageResponse(detail="Member removed", circle_id=circle.id)


@router.post("/{circle_id}/exit", response_model=MessageResponse)
async def request_exit(
    circle_id: uuid.UUID,
    request: ExitRequestCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    membership = await svc.request_exit(session, user, circle, request)
    return MessageResponse(
        detail="Exit request recorded",
        circle_id=circle.id,
        membership_id=membership.id,
    )


@router.post("/{circle_id}/members/{member_id}/exit/{decision}", response_model=MessageResponse)
async def decide_exit(
    circle_id: uuid.UUID,
    member_id: uuid.UUID,
    decision: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    if decision not in ("approve", "reject"):
        raise CirclesBadRequest("decision must be 'approve' or 'reject'")
    circle = await _get_circle_or_404(session, circle_id)
    await svc.decide_exit(session, user, circle, member_id, decision)
    return MessageResponse(detail=f"Exit {decision}d", circle_id=circle.id)


# -------------------------------------------------------- schedules / audit / activity


@router.get("/{circle_id}/schedules", response_model=list[ScheduleResponse])
async def list_schedules(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    return await repo.list_schedules(session, circle.id)


@router.get("/{circle_id}/audit", response_model=list[AuditResponse])
async def list_audit(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    rows = await session.execute(
        select(CircleAudit)
        .where(CircleAudit.circle_id == circle.id)
        .order_by(CircleAudit.created_at)
    )
    return [AuditResponse.model_validate(r) for r in rows.scalars().fetchall()]


@router.get("/{circle_id}/activity", response_model=list[ActivityResponse])
async def list_activity(
    circle_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    circle = await _get_circle_or_404(session, circle_id)
    rows = await session.execute(
        select(CircleActivity)
        .where(CircleActivity.circle_id == circle.id)
        .order_by(CircleActivity.created_at)
    )
    return [ActivityResponse.model_validate(r) for r in rows.scalars().fetchall()]
