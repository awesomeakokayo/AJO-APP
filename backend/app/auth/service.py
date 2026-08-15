import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone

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
from app.core.redis_client import get_redis
from app.core.security import (
    create_access_token,
    create_refresh_token_jwt,
    hash_pin,
    verify_pin,
)
from app.users.models import Role, SecurityEvent, TrustProfile, UserRole

logger = get_logger(__name__)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _generate_otp(user_id: str, purpose: str, ttl: int | None = None) -> str:
    r = await get_redis()
    otp = str(os.urandom(4).hex())[: settings.otp_length]
    key = f"otp:{purpose}:{user_id}"
    await r.set(key, otp, ex=ttl or settings.otp_ttl_seconds)
    return otp


async def _verify_otp(user_id: str, otp: str, purpose: str) -> bool:
    r = await get_redis()
    key = f"otp:{purpose}:{user_id}"
    stored = await r.get(key)
    if stored is None or stored != otp:
        return False
    await r.delete(key)
    return True


async def _is_locked_out(user: User) -> bool:
    if user.locked_until and user.locked_until > datetime.now(timezone.utc):
        return True
    return False


async def _apply_lockout(user: User, session: AsyncSession) -> None:
    attempts = user.failed_login_attempts + 1
    if attempts >= settings.account_lockout_threshold:
        delay = min(
            settings.account_lockout_base_seconds
            * (2 ** (attempts - settings.account_lockout_threshold)),
            settings.account_lockout_max_seconds,
        )
        user.locked_until = datetime.now(timezone.utc) + timedelta(seconds=delay)
    user.failed_login_attempts = attempts


async def _get_trust_level(user_id, session: AsyncSession) -> int:
    result = await session.execute(
        select(TrustProfile.trust_level).where(TrustProfile.user_id == user_id)
    )
    level = result.scalar_one_or_none()
    return level if level is not None else 0


async def _get_user_roles(user_id, session: AsyncSession) -> list[str]:
    result = await session.execute(
        select(Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user_id)
        .order_by(Role.name)
    )
    return list(result.scalars().all())


async def register(
    full_name: str,
    phone: str,
    email: str | None,
    pin: str,
    ip_address: str | None,
    request_id: str | None,
    session: AsyncSession,
) -> User:
    """Create an account (phone-first).

    Email is optional at registration: a phone + PIN is enough to create the
    account, and phone verification alone activates it. When an email IS
    provided here, it is stored and a verification OTP is dispatched, but the
    account never blocks on it. Users without an email add one later via
    ``add_email`` (Settings).
    """
    existing_phone = await session.execute(select(User).where(User.phone == phone))
    if existing_phone.scalar_one_or_none():
        raise ConflictException("Phone number already registered")

    normalized_email = (email or "").strip().lower() or None
    if normalized_email:
        existing_email = await session.execute(
            select(User).where(User.email == normalized_email)
        )
        if existing_email.scalar_one_or_none():
            raise ConflictException("Email already registered")

    now = datetime.now(timezone.utc)
    user = User(
        full_name=full_name,
        phone=phone,
        email=normalized_email,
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

    session.add(
        Verification(
            user_id=user.id,
            verification_type="phone",
            status="not_started",
        )
    )
    if normalized_email:
        session.add(
            Verification(
                user_id=user.id,
                verification_type="email",
                status="not_started",
            )
        )

    audit = AuditLog(
        user_id=user.id,
        action="user.registered",
        metadata_='{"full_name": "'
        + full_name
        + '", "phone": "'
        + phone
        + '", "email": "'
        + (normalized_email or "")
        + '"}',
        ip_address=ip_address,
        request_id=request_id,
    )
    session.add(audit)

    await session.flush()

    phone_otp = await _generate_otp(str(user.id), "phone_verify")
    from app.auth.providers.otp_provider import dispatch_otp

    if settings.otp_console_echo:
        logger.info(
            "OTP for user %s — phone: %s",
            user.id,
            phone_otp,
            extra={"correlation_id": request_id},
        )
    await dispatch_otp(phone, phone_otp)

    if normalized_email:
        email_otp = await _generate_otp(str(user.id), "email_verify")
        if settings.otp_console_echo:
            logger.info(
                "OTP for user %s — email: %s",
                user.id,
                email_otp,
                extra={"correlation_id": request_id},
            )
        from app.auth.providers.email_provider import dispatch_email_otp

        await dispatch_email_otp(normalized_email, email_otp)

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

    # Phone-first activation: a verified phone alone activates the account.
    # Email is optional and added later from Settings, so it must never block
    # entry into the app.
    if user.status == "pending_verification":
        user.status = "active"

    user.updated_at = datetime.now(timezone.utc)

    audit = AuditLog(
        user_id=user.id,
        action="user.phone_verified",
        ip_address=None,
    )
    session.add(audit)
    await session.flush()

    from app.trust.publish import record_and_enqueue

    await record_and_enqueue(
        session,
        "identity.phone_verified",
        user_id=user.id,
        actor="auth",
        source="phone_otp_verification",
        reason="phone verified via otp",
    )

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

    from app.trust.publish import record_and_enqueue

    await record_and_enqueue(
        session,
        "identity.email_verified",
        user_id=user.id,
        actor="auth",
        source="email_otp_verification",
        reason="email verified via otp",
    )

    return user


async def resend_otp(user_id: uuid.UUID, verification_type: str, session: AsyncSession) -> None:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    if verification_type == "phone" and user.phone_verified_at:
        raise BadRequestException("Phone already verified")
    if verification_type == "email":
        if not user.email:
            raise BadRequestException("No email address on this account")
        if user.email_verified_at:
            raise BadRequestException("Email already verified")

    purpose = f"{verification_type}_verify"
    otp = await _generate_otp(str(user.id), purpose)
    if settings.otp_console_echo:
        logger.info(
            "Resent OTP for user %s (%s): %s",
            user.id,
            verification_type,
            otp,
        )
    recipient = user.phone if verification_type == "phone" else user.email
    if verification_type == "phone":
        from app.auth.providers.otp_provider import dispatch_otp

        await dispatch_otp(recipient, otp)
    else:
        from app.auth.providers.email_provider import dispatch_email_otp

        await dispatch_email_otp(recipient, otp)


async def add_email(
    user_id: uuid.UUID,
    email: str,
    session: AsyncSession,
) -> User:
    """Attach (or replace) an email on an existing account from Settings.

    Phone-first accounts start with no email; this is the path they use to
    add one as an optional security/account addition. The new address is
    stored unverified, an email Verification row is upserted, and a fresh OTP
    is dispatched. Verifying it later is the ordinary /auth/verify-email flow.

    Re-adding the same address that is already verified is rejected; re-adding
    the same unverified address just re-dispatches the OTP (idempotent retry).
    """
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")

    normalized = email.strip().lower()

    if user.email and user.email.lower() == normalized and user.email_verified_at:
        raise BadRequestException("Email is already verified on this account")

    if not (user.email and user.email.lower() == normalized and not user.email_verified_at):
        # New or different address: claim it (uniqueness) and store it.
        existing = await session.execute(select(User).where(User.email == normalized))
        other = existing.scalar_one_or_none()
        if other and other.id != user.id:
            raise ConflictException("Email already registered")

        user.email = normalized
        user.email_verified_at = None
        user.updated_at = datetime.now(timezone.utc)

        vrow = await session.execute(
            select(Verification).where(
                Verification.user_id == user.id,
                Verification.verification_type == "email",
            )
        )
        verification = vrow.scalar_one_or_none()
        if verification is None:
            session.add(
                Verification(
                    user_id=user.id,
                    verification_type="email",
                    status="not_started",
                )
            )
        else:
            verification.status = "not_started"
            verification.verified_at = None

        audit = AuditLog(
            user_id=user.id,
            action="user.email_added",
            metadata_=f'{{"email": "{normalized}"}}',
        )
        session.add(audit)
        await session.flush()

    otp = await _generate_otp(str(user.id), "email_verify")
    if settings.otp_console_echo:
        logger.info("OTP for user %s — email: %s", user.id, otp)
    from app.auth.providers.email_provider import dispatch_email_otp

    await dispatch_email_otp(normalized, otp)
    return user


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
        select(Credential).where(Credential.user_id == user.id, Credential.credential_type == "pin")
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

        if user.failed_login_attempts >= settings.account_lockout_threshold:
            from app.trust.publish import record_and_enqueue

            security_event = SecurityEvent(
                user_id=user.id,
                event_type="failed_login_threshold",
                triggered_step_up="pending",
                created_at=datetime.now(timezone.utc),
            )
            session.add(security_event)
            await record_and_enqueue(
                session,
                "security.failed_login_threshold",
                user_id=user.id,
                actor="auth",
                source="login",
                reason="failed login attempts reached lockout threshold",
                metadata={"failed_login_attempts": user.failed_login_attempts},
            )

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
    trust_level = await _get_trust_level(user.id, session)
    roles = await _get_user_roles(user.id, session)
    access_token = create_access_token(
        str(user.id),
        trust_level=trust_level,
        roles=roles,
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


async def _revoke_token_family(family_id, session: AsyncSession) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.status == "active")
        .values(status="revoked")
    )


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
        # Genuine reuse: the token was already consumed. Revoke the entire
        # session family and force re-authentication.
        await _revoke_token_family(token.family_id, session)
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

    # Atomic claim: only one concurrent request can transition active -> rotated.
    claimed = await session.execute(
        update(RefreshToken)
        .where(RefreshToken.id == token.id, RefreshToken.status == "active")
        .values(status="rotated")
        .returning(RefreshToken.id)
    )
    if claimed.scalar_one_or_none() is None:
        # We lost the race to another request using the same token.
        await _revoke_token_family(token.family_id, session)
        session.add(
            AuditLog(
                user_id=token.user_id,
                action="token.reuse_detected",
                metadata_=f'{{"family_id": "{token.family_id}", "mode": "race"}}',
            )
        )
        await session.flush()
        raise UnauthorizedException(
            "Refresh token reuse detected. All sessions in this family have been revoked."
        )

    # Successor stays in the same session family so reuse of any prior token
    # in the chain revokes the whole session.
    roles = await _get_user_roles(token.user_id, session)
    new_access = create_access_token(str(token.user_id), roles=roles)
    new_refresh = create_refresh_token_jwt(str(token.user_id), str(token.family_id))

    new_token = RefreshToken(
        user_id=token.user_id,
        device_id=token.device_id,
        token_hash=_hash_token(new_refresh),
        family_id=token.family_id,
        issued_at=now,
        expires_at=now + timedelta(days=settings.refresh_token_ttl_days),
        status="active",
        replaced_by=None,
    )
    session.add(new_token)
    await session.flush()
    # Link the chain only after flush: RefreshToken.id is a column default
    # applied at INSERT time, so reading it before flush yields None and the
    # audit chain (replaced_by) silently breaks (M2).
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
        select(Credential).where(Credential.user_id == user_id, Credential.credential_type == "pin")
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


async def request_pin_reset(identifier: str, session: AsyncSession) -> None:
    """Send a PIN-reset OTP only to a real, non-banned account (M5).

    Unknown identifiers and banned/deactivated accounts are treated exactly
    like a successful dispatch (no OTP, same response) so the endpoint cannot
    be used for account enumeration or OTP bombing of arbitrary addresses.
    Per-identifier rate limiting is enforced at the router.
    """
    result = await session.execute(
        select(User).where((User.phone == identifier) | (User.email == identifier))
    )
    user = result.scalar_one_or_none()
    if user is None or user.status in ("banned", "deactivated"):
        return

    r = await get_redis()
    reset_key = f"pin_reset:{identifier}"
    await r.delete(reset_key)
    otp = str(os.urandom(4).hex())[: settings.otp_length]
    await r.set(reset_key, otp, ex=settings.otp_ttl_seconds)
    if settings.otp_console_echo:
        logger.info("PIN reset OTP for %s: %s", identifier, otp)
    if "@" in identifier:
        from app.auth.providers.email_provider import dispatch_email_otp

        await dispatch_email_otp(identifier, otp)
    else:
        from app.auth.providers.otp_provider import dispatch_otp

        await dispatch_otp(identifier, otp)


async def confirm_pin_reset(
    identifier: str,
    otp: str,
    new_pin: str,
    session: AsyncSession,
) -> User:
    r = await get_redis()
    reset_key = f"pin_reset:{identifier}"
    stored = await r.get(reset_key)
    if stored is None or stored != otp:
        raise BadRequestException("Invalid or expired OTP")
    await r.delete(reset_key)

    result = await session.execute(
        select(User).where((User.phone == identifier) | (User.email == identifier))
    )
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundException("User not found")
    if user.status in ("banned", "deactivated"):
        raise ForbiddenException("Account is not accessible")

    cred_result = await session.execute(
        select(Credential).where(Credential.user_id == user.id, Credential.credential_type == "pin")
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

    from app.trust.publish import record_and_enqueue

    await record_and_enqueue(
        session,
        "security.pin_reset",
        user_id=user.id,
        actor="auth",
        source="pin_reset",
        reason="pin reset via otp",
    )

    revoked = await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.status == "active")
        .values(status="revoked")
    )
    await session.execute(
        update(Device)
        .where(Device.user_id == user.id, Device.status != "revoked")
        .values(status="revoked")
    )
    session.add(
        AuditLog(
            user_id=user.id,
            action="user.pin_reset_sessions_revoked",
            metadata_=f'{{"revoked_tokens": {revoked.rowcount}}}',
        )
    )
    await session.flush()

    return user
