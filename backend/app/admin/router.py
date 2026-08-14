import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_admin_role
from app.auth.models import User
from app.db.base import get_session

from .service import (
    ban_user,
    get_verification_queue,
    override_trust_level,
    reinstate_user,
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
