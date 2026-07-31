import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog, Credential, Device, RefreshToken, User, Verification
from app.core.config import settings
from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
    TooManyRequestsException,
    UnauthorizedException,
)
from app.core.logging_ import get_logger
from app.core.security import (
    create_access_token,
    create_refresh_token_jwt,
    hash_pin,
    verify_pin,
)
from app.users.models import SecurityEvent, TrustProfile

logger = get_logger(__name__)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _get_redis() -> aioredis.Redis:
    return await aioredis.from_url(settings.redis_url, decode_responses=True)


async def _generate_otp(user_id: str, purpose: str, ttl: int | None = None) -> str:
    r = await _get_redis()
    otp = str(os.urandom(4).hex())[: settings.otp_length]
    key = f"otp:{purpose}:{user_id}"
    await r.setex(key, ttl or settings.otp_ttl_seconds, otp)
    await r.close()
    return otp


async def _verify_otp(user_id: str, otp: str, purpose: str) -> bool:
    r = await _get_redis()
    key = f"otp:{purpose}:{user_id}"
    stored = await r.get(key)
    if stored is None or stored != otp:
        await r.close()
        return False
    await r.delete(key)
    await r.close()
    return True


async def _is_locked_out(user: User) -> bool:
    if user.locked_until and user.locked_until > datetime.now(timezone.utc):
        return True
    return False


async def _apply_lockout(user: User, session: AsyncSession) -> None:
    attempts = user.failed_login_attempts + 1
    if attempts >= settings.account_lockout_threshold:
        delay = min(
            settings.account_lockout_base_seconds * (2 ** (attempts - settings.account_lockout_threshold)),
            settings.account_lockout_max_seconds,
        )
        user.locked_until = datetime.now(timezone.utc) + timedelta(seconds=delay)
    user.failed_login_attempts = attempts


async def register(
    full_name: str,
    phone: str,
    email: str,
    pin: str,
    ip_address: str | None,
    request_id: str | None,
    session: AsyncSession,
) -> User:
    existing_phone = await session.execute(select(User).where(User.phone == phone))
    if existing_phone.scalar_one_or_none():
        raise ConflictException("Phone number already registered")

    existing_email = await session.execute(select(User).where(User.email == email))
    if existing_email.scalar_one_or_none():
        raise ConflictException("Email already registered")

    now = datetime.now(timezone.utc)
    user = User(
        full_name=full_name,
        phone=phone,
        email=email,
        status="pending_verification",
        created_at=now,
        updated_at=now,
    )
    session.add(user)
    await session.flush()

    credential = Credential(
        user_id=user.id,
        credential_type="pin",
        hash=hash_pin(pin),
        hash_algo_version=1,
        updated_at=now,
    )
    session.add(credential)

    trust_profile = TrustProfile(
        user_id=user.id,
        created_at=now,
    )
    session.add(trust_profile)

    for vtype in ("phone", "email"):
        verification = Verification(
            user_id=user.id,
            verification_type=vtype,
            status="not_started",
        )
        session.add(verification)

    audit = AuditLog(
        user_id=user.id,
        action="user.registered",
        metadata_='{"full_name": "' + full_name + '", "phone": "' + phone + '", "email": "' + email + '"}',
        ip_address=ip_address,
        request_id=request_id,
    )
    session.add(audit)

    await session.flush()

    phone_otp = await _generate_otp(str(user.id), "phone_verify")
    email_otp = await _generate_otp(str(user.id), "email_verify")
    logger.info(
        "OTP for user %s — phone: %s, email: %s",
        user.id, phone_otp, email_otp,
        extra={"correlation_id": request_id},
    )

    return user


async def verify_phone(user_id: uuid.UUID, otp: str, session: AsyncSession) -> User:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    valid = await _verify_otp(str(user.id), otp, "phone_verify")
    if not valid:
        raise BadRequestException("Invalid or expired OTP")

    user.phone_verified_at = datetime.now(timezone.utc)
    await session.execute(
        update(Verification)
        .where(Verification.user_id == user.id, Verification.verification_type == "phone")
        .values(status="verified", verified_at=datetime.now(timezone.utc))
    )

    if user.phone_verified_at and user.email_verified_at:
        user.status = "active"

    user.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=user.id,
        action="user.phone_verified",
        ip_address=None,
    )
    session.add(audit)
    await session.flush()

    return user


async def verify_email(user_id: uuid.UUID, otp: str, session: AsyncSession) -> User:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    valid = await _verify_otp(str(user.id), otp, "email_verify")
    if not valid:
        raise BadRequestException("Invalid or expired OTP")

    user.email_verified_at = datetime.now(timezone.utc)
    await session.execute(
        update(Verification)
        .where(Verification.user_id == user.id, Verification.verification_type == "email")
        .values(status="verified", verified_at=datetime.now(timezone.utc))
    )

    if user.phone_verified_at and user.email_verified_at:
        user.status = "active"

    user.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=user.id,
        action="user.email_verified",
        ip_address=None,
    )
    session.add(audit)
    await session.flush()

    return user


async def resend_otp(user_id: uuid.UUID, verification_type: str, session: AsyncSession) -> None:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    if verification_type == "phone" and user.phone_verified_at:
        raise BadRequestException("Phone already verified")
    if verification_type == "email" and user.email_verified_at:
        raise BadRequestException("Email already verified")

    purpose = f"{verification_type}_verify"
    otp = await _generate_otp(str(user.id), purpose)
    logger.info(
        "Resent OTP for user %s (%s): %s",
        user.id, verification_type, otp,
    )


async def login(
    identifier: str,
    pin: str,
    device_fingerprint: str | None,
    ip_address: str | None,
    request_id: str | None,
    session: AsyncSession,
) -> tuple[User, str, str, str]:
    result = await session.execute(
        select(User).where((User.phone == identifier) | (User.email == identifier))
    )
    user = result.scalar_one_or_none()
    if not user:
        raise UnauthorizedException("Invalid credentials")

    if user.status in ("banned", "deactivated"):
        raise ForbiddenException("Account is not accessible")

    if await _is_locked_out(user):
        raise TooManyRequestsException("Account temporarily locked. Try again later.")

    cred_result = await session.execute(
        select(Credential).where(
            Credential.user_id == user.id, Credential.credential_type == "pin"
        )
    )
    credential = cred_result.scalar_one_or_none()
    if not credential or not verify_pin(pin, credential.hash):
        await _apply_lockout(user, session)
        await session.flush()

        audit = AuditLog(
            user_id=user.id,
            action="user.login_failed",
            ip_address=ip_address,
            request_id=request_id,
        )
        session.add(audit)
        await session.flush()
        raise UnauthorizedException("Invalid credentials")

    user.failed_login_attempts = 0
    user.locked_until = None
    user.updated_at = datetime.now(timezone.utc)
    await session.flush()

    now = datetime.now(timezone.utc)
    device = None
    if device_fingerprint:
        device_result = await session.execute(
            select(Device).where(
                Device.user_id == user.id,
                Device.device_fingerprint == device_fingerprint,
            )
        )
        device = device_result.scalar_one_or_none()
        if device:
            device.last_seen_at = now
            if device.status == "revoked":
                raise ForbiddenException("Device has been revoked")
        else:
            device = Device(
                user_id=user.id,
                device_fingerprint=device_fingerprint,
                status="unrecognized",
            )
            session.add(device)

            security_event = SecurityEvent(
                user_id=user.id,
                event_type="new_device",
                triggered_step_up="pending",
                created_at=now,
            )
            session.add(security_event)
        await session.flush()

    family_id = str(uuid.uuid4())
    access_token = create_access_token(
        str(user.id),
        trust_level=getattr(user, "trust_level", 0),
        roles=[],
    )
    refresh_token_str = create_refresh_token_jwt(str(user.id), family_id)

    refresh_token = RefreshToken(
        user_id=user.id,
        device_id=device.id if device else None,
        token_hash=_hash_token(refresh_token_str),
        family_id=family_id,
        issued_at=now,
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        status="active",
    )
    session.add(refresh_token)

    audit = AuditLog(
        user_id=user.id,
        action="user.login",
        ip_address=ip_address,
        request_id=request_id,
    )
    session.add(audit)
    await session.flush()

    return user, access_token, refresh_token_str, str(family_id)


async def rotate_refresh_token(
    refresh_token_str: str,
    session: AsyncSession,
) -> tuple[str, str]:
    token_hash = _hash_token(refresh_token_str)
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    token = result.scalar_one_or_none()
    if not token:
        raise UnauthorizedException("Invalid refresh token")

    now = datetime.now(timezone.utc)

    if token.status == "revoked":
        raise UnauthorizedException("Refresh token revoked")
    if token.status == "expired" or (token.expires_at and token.expires_at < now):
        token.status = "expired"
        await session.flush()
        raise UnauthorizedException("Refresh token expired")

    if token.status == "rotated":
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token.family_id)
            .values(status="revoked")
        )
        audit = AuditLog(
            user_id=token.user_id,
            action="token.reuse_detected",
            metadata_=f'{{"family_id": "{token.family_id}"}}',
        )
        session.add(audit)
        await session.flush()
        raise UnauthorizedException(
            "Refresh token reuse detected. All sessions in this family have been revoked."
        )

    token.status = "rotated"
    await session.flush()

    new_family_id = str(uuid.uuid4())
    new_access = create_access_token(str(token.user_id))
    new_refresh = create_refresh_token_jwt(str(token.user_id), new_family_id)

    new_token = RefreshToken(
        user_id=token.user_id,
        device_id=token.device_id,
        token_hash=_hash_token(new_refresh),
        family_id=new_family_id,
        issued_at=now,
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        status="active",
        replaced_by=None,
    )
    session.add(new_token)
    token.replaced_by = new_token.id
    await session.flush()

    return new_access, new_refresh


async def logout(
    refresh_token_str: str,
    session: AsyncSession,
) -> None:
    token_hash = _hash_token(refresh_token_str)
    result = await session.execute(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )
    token = result.scalar_one_or_none()
    if token:
        token.status = "revoked"
        audit = AuditLog(
            user_id=token.user_id,
            action="user.logout",
        )
        session.add(audit)
        await session.flush()


async def logout_all(user_id: uuid.UUID, session: AsyncSession) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.status == "active")
        .values(status="revoked")
    )
    await session.execute(
        update(Device)
        .where(Device.user_id == user_id, Device.status != "revoked")
        .values(status="revoked")
    )
    audit = AuditLog(
        user_id=user_id,
        action="user.logout_all",
    )
    session.add(audit)
    await session.flush()


async def change_pin(
    user_id: uuid.UUID,
    current_pin: str,
    new_pin: str,
    session: AsyncSession,
) -> None:
    result = await session.execute(
        select(Credential).where(
            Credential.user_id == user_id, Credential.credential_type == "pin"
        )
    )
    credential = result.scalar_one_or_none()
    if not credential:
        raise NotFoundException("PIN credential not found")

    if not verify_pin(current_pin, credential.hash):
        raise BadRequestException("Current PIN is incorrect")

    credential.hash = hash_pin(new_pin)
    credential.updated_at = datetime.now(timezone.utc)

    now = datetime.now(timezone.utc)
    security_event = SecurityEvent(
        user_id=user_id,
        event_type="pin_changed",
        triggered_step_up="pending",
        created_at=now,
    )
    session.add(security_event)

    audit = AuditLog(
        user_id=user_id,
        action="user.pin_changed",
    )
    session.add(audit)
    await session.flush()


async def request_pin_reset(identifier: str) -> None:
    r = await _get_redis()
    reset_key = f"pin_reset:{identifier}"
    await r.delete(reset_key)
    otp = str(os.urandom(4).hex())[: settings.otp_length]
    await r.setex(reset_key, settings.otp_ttl_seconds, otp)
    logger.info("PIN reset OTP for %s: %s", identifier, otp)
    await r.close()


async def confirm_pin_reset(
    identifier: str,
    otp: str,
    new_pin: str,
    session: AsyncSession,
) -> User:
    r = await _get_redis()
    reset_key = f"pin_reset:{identifier}"
    stored = await r.get(reset_key)
    if stored is None or stored != otp:
        await r.close()
        raise BadRequestException("Invalid or expired OTP")
    await r.delete(reset_key)
    await r.close()

    result = await session.execute(
        select(User).where((User.phone == identifier) | (User.email == identifier))
    )
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    cred_result = await session.execute(
        select(Credential).where(
            Credential.user_id == user.id, Credential.credential_type == "pin"
        )
    )
    credential = cred_result.scalar_one_or_none()
    if credential:
        credential.hash = hash_pin(new_pin)
        credential.updated_at = datetime.now(timezone.utc)
    else:
        credential = Credential(
            user_id=user.id,
            credential_type="pin",
            hash=hash_pin(new_pin),
            hash_algo_version=1,
            updated_at=datetime.now(timezone.utc),
        )
        session.add(credential)

    now = datetime.now(timezone.utc)
    security_event = SecurityEvent(
        user_id=user.id,
        event_type="pin_reset",
        triggered_step_up="pending",
        created_at=now,
    )
    session.add(security_event)

    audit = AuditLog(
        user_id=user.id,
        action="user.pin_reset",
    )
    session.add(audit)
    await session.flush()

    return user
