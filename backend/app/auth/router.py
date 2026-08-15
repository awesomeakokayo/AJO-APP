from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_active_user
from app.auth.models import User
from app.auth.schemas import (
    AddEmailRequest,
    AddEmailResponse,
    ChangePinRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResendOTPRequest,
    ResetPinConfirmRequest,
    ResetPinRequest,
    TokenResponse,
    VerifyOTPRequest,
)
from app.auth.service import (
    add_email,
    change_pin,
    confirm_pin_reset,
    login,
    logout,
    logout_all,
    register,
    request_pin_reset,
    resend_otp,
    rotate_refresh_token,
    verify_email,
    verify_phone,
)
from app.core.rate_limit import rate_limiter
from app.db.base import get_session

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", status_code=201)
async def register_endpoint(
    body: RegisterRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    user = await register(
        full_name=body.full_name,
        phone=body.phone,
        email=body.email,
        pin=body.pin,
        ip_address=request.client.host if request.client else None,
        request_id=getattr(request.state, "correlation_id", None),
        session=session,
    )
    return {"user_id": str(user.id), "status": user.status}


@router.post("/verify-phone")
async def verify_phone_endpoint(
    body: VerifyOTPRequest,
    session: AsyncSession = Depends(get_session),
):
    await rate_limiter.check_account(str(body.user_id), "otp_verify")
    user = await verify_phone(body.user_id, body.otp, session)
    return {"status": user.status, "phone_verified": True}


@router.post("/verify-email")
async def verify_email_endpoint(
    body: VerifyOTPRequest,
    session: AsyncSession = Depends(get_session),
):
    await rate_limiter.check_account(str(body.user_id), "otp_verify")
    user = await verify_email(body.user_id, body.otp, session)
    return {"status": user.status, "email_verified": True}


@router.post("/email", response_model=AddEmailResponse)
async def add_email_endpoint(
    body: AddEmailRequest,
    user: User = Depends(require_active_user),
    session: AsyncSession = Depends(get_session),
):
    """Attach an email to an account (phone-first onboarding completes later)."""
    await rate_limiter.check_account(str(user.id), "otp_request")
    await add_email(user.id, body.email, session)
    return AddEmailResponse(
        email=body.email.strip().lower(),
        message="OTP sent to email",
    )


@router.post("/resend-otp")
async def resend_otp_endpoint(
    body: ResendOTPRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    ip = request.client.host if request.client else "unknown"
    await rate_limiter.check_ip(ip, "otp_request")
    await rate_limiter.check_account(str(body.user_id), "otp_request")
    await resend_otp(body.user_id, body.verification_type, session)
    return {"message": "OTP sent"}


@router.post("/login", response_model=TokenResponse)
async def login_endpoint(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    ip = request.client.host if request.client else "unknown"
    await rate_limiter.check_ip(ip, "login")
    identifier = body.identifier
    await rate_limiter.check_account(identifier, "login")

    user, access_token, refresh_token_str, _ = await login(
        identifier=body.identifier,
        pin=body.pin,
        device_fingerprint=body.device_fingerprint,
        ip_address=ip,
        request_id=getattr(request.state, "correlation_id", None),
        session=session,
    )
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token_str,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_endpoint(
    body: RefreshRequest,
    session: AsyncSession = Depends(get_session),
):
    access, new_refresh = await rotate_refresh_token(body.refresh_token, session)
    return TokenResponse(access_token=access, refresh_token=new_refresh)


@router.post("/logout")
async def logout_endpoint(
    body: RefreshRequest,
    session: AsyncSession = Depends(get_session),
):
    await logout(body.refresh_token, session)
    return {"message": "Logged out"}


@router.post("/logout-all")
async def logout_all_endpoint(
    user: User = Depends(require_active_user),
    session: AsyncSession = Depends(get_session),
):
    await logout_all(user.id, session)
    return {"message": "All sessions revoked"}


@router.post("/pin/change")
async def change_pin_endpoint(
    body: ChangePinRequest,
    user: User = Depends(require_active_user),
    session: AsyncSession = Depends(get_session),
):
    await change_pin(user.id, body.current_pin, body.new_pin, session)
    return {"message": "PIN changed"}


@router.post("/pin/reset/request")
async def pin_reset_request_endpoint(
    body: ResetPinRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    ip = request.client.host if request.client else "unknown"
    await rate_limiter.check_ip(ip, "pin_reset")
    # Per-identifier rate limit so a single address cannot be OTP-bombed
    # (M5); the service itself only dispatches to real, non-banned accounts.
    await rate_limiter.check_account(body.identifier, "pin_reset")
    await request_pin_reset(body.identifier, session)
    return {"message": "If the account exists, an OTP has been sent"}


@router.post("/pin/reset/confirm")
async def pin_reset_confirm_endpoint(
    body: ResetPinConfirmRequest,
    session: AsyncSession = Depends(get_session),
):
    await rate_limiter.check_account(body.identifier, "pin_reset")
    await confirm_pin_reset(body.identifier, body.otp, body.new_pin, session)
    return {"message": "PIN reset successfully"}
