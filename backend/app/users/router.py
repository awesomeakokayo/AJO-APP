import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.db.base import get_session
from app.users.privacy import (
    export_user_data,
    get_preferences,
    request_account_deletion,
    update_preferences,
)
from app.users.schemas import (
    PublicProfileResponse,
    TrustProfileResponse,
    UserPreferencesUpdate,
    UserPreferencesResponse,
    UserProfileResponse,
)
from app.users.service import get_trust_profile, get_user_profile

router = APIRouter(tags=["users"])


@router.get("/users/me", response_model=UserProfileResponse)
async def get_my_profile(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    trust = await get_trust_profile(user.id, session)
    return UserProfileResponse(
        id=user.id,
        full_name=user.full_name,
        phone=user.phone,
        email=user.email,
        phone_verified_at=user.phone_verified_at,
        email_verified_at=user.email_verified_at,
        status=user.status,
        trust_level=trust.trust_level,
        created_at=user.created_at,
    )


@router.get("/users/me/trust-profile", response_model=TrustProfileResponse)
async def get_my_trust_profile(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    trust = await get_trust_profile(user.id, session)
    return TrustProfileResponse(
        identity_confidence=trust.identity_confidence,
        contribution_reliability=trust.contribution_reliability,
        community_rating=trust.community_rating,
        organizer_rating=trust.organizer_rating,
        financial_stability=trust.financial_stability,
        overall_trust_index=trust.overall_trust_index,
        trust_level=trust.trust_level,
        last_recalculated_at=trust.last_recalculated_at,
    )


@router.get("/users/{user_id}/public-profile", response_model=PublicProfileResponse)
async def get_public_profile(
    user_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
):
    user = await get_user_profile(user_id, session)
    trust = await get_trust_profile(user_id, session)
    return PublicProfileResponse(
        user_id=user.id,
        full_name=user.full_name,
        trust_level=trust.trust_level,
        status=user.status,
        member_since=str(user.created_at),
    )


@router.get("/users/me/preferences", response_model=UserPreferencesResponse)
async def get_my_preferences(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    prefs = await get_preferences(session, user.id)
    return UserPreferencesResponse(
        email_notifications=prefs.email_notifications,
        sms_notifications=prefs.sms_notifications,
        push_notifications=prefs.push_notifications,
        marketing_opt_in=prefs.marketing_opt_in,
    )


@router.patch("/users/me/preferences", response_model=UserPreferencesResponse)
async def patch_my_preferences(
    payload: UserPreferencesUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    prefs = await update_preferences(
        session,
        user.id,
        email_notifications=payload.email_notifications,
        sms_notifications=payload.sms_notifications,
        push_notifications=payload.push_notifications,
        marketing_opt_in=payload.marketing_opt_in,
    )
    await session.commit()
    return UserPreferencesResponse(
        email_notifications=prefs.email_notifications,
        sms_notifications=prefs.sms_notifications,
        push_notifications=prefs.push_notifications,
        marketing_opt_in=prefs.marketing_opt_in,
    )


@router.post("/users/me/data-export", response_model=None)
async def export_my_data(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await export_user_data(session, user.id)


@router.post("/users/me/delete-account", status_code=204)
async def delete_my_account(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    await request_account_deletion(session, user.id)
    await session.commit()
