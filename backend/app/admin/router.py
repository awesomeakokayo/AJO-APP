import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_admin_role
from app.auth.models import User
from app.db.base import get_session

from .service import (
    assign_role,
    ban_user,
    get_verification_queue,
    list_webhook_failures,
    override_trust_level,
    reinstate_user,
    revoke_role,
    suspend_user,
)

router = APIRouter(prefix="/admin", tags=["admin"])


class TrustLevelOverrideRequest(BaseModel):
    reason: str = Field(..., min_length=1)
    trust_level: int = Field(..., ge=0, le=5)


class AdminActionRequest(BaseModel):
    reason: str = Field(..., min_length=1)


@router.get("/verification-queue")
async def verification_queue(
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    queue = await get_verification_queue(session)
    return {"queue": queue}


@router.get("/payments/webhook-failures")
async def webhook_failures(
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    """Operator view of money-relevant webhook failures (failed / unresolved)."""
    return {"failures": await list_webhook_failures(session)}


@router.post("/users/{user_id}/trust-level/override")
async def trust_level_override(
    user_id: uuid.UUID,
    body: TrustLevelOverrideRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    await override_trust_level(user_id, body.trust_level, body.reason, admin.id, session)
    return {"message": "Trust level overridden"}


@router.post("/users/{user_id}/suspend")
async def suspend_user_endpoint(
    user_id: uuid.UUID,
    body: AdminActionRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    await suspend_user(user_id, body.reason, admin.id, session)
    return {"message": "User suspended"}


@router.post("/users/{user_id}/reinstate")
async def reinstate_user_endpoint(
    user_id: uuid.UUID,
    body: AdminActionRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    await reinstate_user(user_id, body.reason, admin.id, session)
    return {"message": "User reinstated"}


@router.post("/users/{user_id}/ban")
async def ban_user_endpoint(
    user_id: uuid.UUID,
    body: AdminActionRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    await ban_user(user_id, body.reason, admin.id, session)
    return {"message": "User banned"}


@router.post("/users/{user_id}/roles/admin")
async def assign_admin_role_endpoint(
    user_id: uuid.UUID,
    body: AdminActionRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    """Grant the admin role to a user (the documented role-assignment path)."""
    await assign_role(
        session, user_id=user_id, role_name="admin", reason=body.reason, admin_id=admin.id
    )
    return {"message": "Admin role assigned"}


@router.post("/users/{user_id}/roles/admin/revoke")
async def revoke_admin_role_endpoint(
    user_id: uuid.UUID,
    body: AdminActionRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_admin_role),
):
    """Remove the admin role from a user, with an audit trail."""
    await revoke_role(
        session, user_id=user_id, role_name="admin", reason=body.reason, admin_id=admin.id
    )
    return {"message": "Admin role revoked"}
