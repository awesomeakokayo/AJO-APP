"""Identity / KYC verification service.

Thin router: all provider calls go through `_call_with_retry`, which bounds
retries so transient provider failures surface as a stable 503 instead of a
raw 500. Successful verifications write a Verification + AuditLog row and
enqueue the matching trust event.
"""

import uuid
from datetime import datetime, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog, User, Verification
from app.auth.providers.identity_provider import (
    DojahProvider,
    get_face_liveness_provider,
    get_identity_provider,
)
from app.core.exceptions import BadRequestException, ProviderUnavailableException
from app.core.logging_ import get_logger

logger = get_logger(__name__)

MAX_PROVIDER_RETRIES = 1


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_dojah(provider) -> bool:
    return isinstance(provider, DojahProvider)


async def _call_with_retry(coro_factory, provider: str, operation: str):
    """Run a provider call with one bounded retry on transient failures."""
    attempts = 0
    while True:
        try:
            return await coro_factory()
        except (httpx.HTTPError, OSError) as exc:
            attempts += 1
            if attempts > MAX_PROVIDER_RETRIES:
                logger.error(
                    "Provider %s %s failed after %d attempts: %s",
                    provider,
                    operation,
                    attempts,
                    exc,
                )
                raise ProviderUnavailableException(
                    f"{operation} is unavailable; try again shortly"
                ) from exc
            logger.warning(
                "Provider %s %s transient failure (attempt %d/%d): %s",
                provider,
                operation,
                attempts,
                MAX_PROVIDER_RETRIES,
                exc,
            )
        except Exception as exc:
            logger.exception("Unexpected provider error %s %s", provider, operation)
            raise ProviderUnavailableException(f"{operation} could not be completed") from exc


async def _record_result(
    session: AsyncSession,
    user_id: uuid.UUID,
    vtype: str,
    result: dict,
    action: str,
    metadata_str: str,
) -> None:
    verified = bool(result.get("verified", False))
    verification = Verification(
        user_id=user_id,
        verification_type=vtype,
        provider=result.get("provider"),
        provider_reference=result.get("reference"),
        status="verified" if verified else "failed",
        verified_at=_utcnow() if verified else None,
    )
    session.add(verification)
    session.add(AuditLog(user_id=user_id, action=action, metadata_=metadata_str))
    await session.flush()

    if not verified:
        return

    event_type_by_vtype = {
        "nin": "identity.nin_verified",
        "bvn": "identity.bvn_verified",
        "bank": "identity.bank_verified",
        "face": "identity.face_verified",
        "document": "identity.document_verified",
    }.get(vtype)
    if event_type_by_vtype:
        from app.trust.publish import record_and_enqueue

        await record_and_enqueue(
            session,
            event_type_by_vtype,
            user_id=user_id,
            actor="auth",
            source=f"{vtype}_verification",
            reason=f"{vtype} verified via provider",
            related_entity_ref=result.get("reference"),
        )


async def verify_nin(session: AsyncSession, user: User, nin: str) -> dict:
    provider = get_identity_provider()
    name_parts = user.full_name.split()
    first = name_parts[0]
    last = name_parts[-1] if len(name_parts) > 1 else first

    async def _call():
        return await provider.verify_nin(nin, first, last)

    result = await _call_with_retry(_call, "dojah", "nin")
    await _record_result(
        session,
        user.id,
        "nin",
        result,
        "user.nin_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}',
    )
    return {"verified": result.get("verified", False), "reference": result.get("reference")}


async def verify_bvn(
    session: AsyncSession, user: User, bvn: str, account_number: str | None
) -> dict:
    provider = get_identity_provider()

    async def _call():
        return await provider.verify_bvn(bvn, account_number)

    result = await _call_with_retry(_call, "dojah", "bvn")
    await _record_result(
        session,
        user.id,
        "bvn",
        result,
        "user.bvn_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}',
    )
    return {"verified": result.get("verified", False), "reference": result.get("reference")}


async def verify_bank_account(
    session: AsyncSession, user: User, account_number: str, bank_code: str
) -> dict:
    provider = get_identity_provider()

    async def _call():
        return await provider.verify_bank_account(account_number, bank_code)

    result = await _call_with_retry(_call, "dojah", "bank_account")
    await _record_result(
        session,
        user.id,
        "bank",
        result,
        "user.bank_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}',
    )
    return {"verified": result.get("verified", False), "reference": result.get("reference")}


async def verify_face(
    session: AsyncSession,
    user: User,
    image_data: bytes,
    selfie_data: bytes | None,
) -> dict:
    provider = get_face_liveness_provider()

    async def _call():
        if _is_dojah(provider):
            return await provider.verify_face(image_data, selfie_data)
        return await provider.verify_liveness(image_data)

    result = await _call_with_retry(_call, "dojah", "face")
    await _record_result(
        session,
        user.id,
        "face",
        result,
        "user.face_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}',
    )
    return {"verified": result.get("verified", False)}


async def verify_document(
    session: AsyncSession, user: User, document_type: str, image_data: bytes
) -> dict:
    valid_types = {"voter_id", "passport", "drivers_license", "international_passport"}
    if document_type not in valid_types:
        raise BadRequestException(
            f"Invalid document type. Must be one of: {', '.join(sorted(valid_types))}"
        )

    provider = get_identity_provider()

    if not _is_dojah(provider):
        result = {"verified": False, "provider": "console", "reference": None}
    else:

        async def _call():
            return await provider.verify_document(document_type, image_data)

        result = await _call_with_retry(_call, "dojah", "document")

    await _record_result(
        session,
        user.id,
        "document",
        result,
        "user.document_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}, "type": "{document_type}"}}',
    )
    return {"verified": result.get("verified", False)}


async def aml_screening(session: AsyncSession, user: User, first_name: str, last_name: str) -> dict:
    provider = get_identity_provider()

    if not _is_dojah(provider):
        result = {"flagged": False, "hits": [], "provider": "console"}
    else:

        async def _call():
            return await provider.aml_screening(first_name, last_name)

        result = await _call_with_retry(_call, "dojah", "aml")

    session.add(
        AuditLog(
            user_id=user.id,
            action="user.aml_screening",
            metadata_=(
                f'{{"flagged": {str(result.get("flagged", False)).lower()},'
                f' "hits": {len(result.get("hits", []))}}}'
            ),
        )
    )
    await session.flush()
    return {"flagged": result.get("flagged", False), "hits": result.get("hits", [])}
