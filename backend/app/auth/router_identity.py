from fastapi import APIRouter, Depends, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import AuditLog, User, Verification
from app.auth.providers.identity_provider import (
    DojahProvider,
    get_face_liveness_provider,
    get_identity_provider,
)
from app.db.base import get_session

router = APIRouter(prefix="/identity", tags=["identity"])


class VerifyNINRequest(BaseModel):
    nin: str = Field(..., min_length=11, max_length=11)


class VerifyBVNRequest(BaseModel):
    bvn: str = Field(..., min_length=11, max_length=11)
    account_number: str | None = None


class VerifyBankRequest(BaseModel):
    account_number: str = Field(..., min_length=10, max_length=10)
    bank_code: str = Field(..., min_length=1, max_length=10)


class VerifyDocumentRequest(BaseModel):
    document_type: str = Field(..., pattern="^(voter_id|passport|drivers_license|international_passport)$")


class AMLScreeningRequest(BaseModel):
    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)


async def _write_verification(
    user_id, vtype, provider, reference, verified, session
):
    verification = Verification(
        user_id=user_id,
        verification_type=vtype,
        provider=provider,
        provider_reference=reference,
        status="verified" if verified else "failed",
    )
    session.add(verification)
    return verification


async def _write_audit(user_id, action, metadata_str, session):
    audit = AuditLog(user_id=user_id, action=action, metadata_=metadata_str)
    session.add(audit)


@router.post("/verify-nin")
async def verify_nin(
    body: VerifyNINRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    provider = get_identity_provider()
    if isinstance(provider, DojahProvider):
        result = await provider.verify_nin(body.nin, user.full_name.split()[0], user.full_name.split()[-1])
    else:
        result = await provider.verify_nin(body.nin, user.full_name.split()[0], user.full_name.split()[-1])

    await _write_verification(
        user.id, "nin", result.get("provider"), result.get("reference"),
        result.get("verified", False), session,
    )
    await _write_audit(
        user.id, "user.nin_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}', session,
    )
    await session.flush()
    return {"verified": result.get("verified", False), "reference": result.get("reference")}


@router.post("/verify-bvn")
async def verify_bvn(
    body: VerifyBVNRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    provider = get_identity_provider()
    result = await provider.verify_bvn(body.bvn, body.account_number)

    await _write_verification(
        user.id, "bvn", result.get("provider"), result.get("reference"),
        result.get("verified", False), session,
    )
    await _write_audit(
        user.id, "user.bvn_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}', session,
    )
    await session.flush()
    return {"verified": result.get("verified", False), "reference": result.get("reference")}


@router.post("/verify-face")
async def verify_face(
    file: UploadFile,
    selfie: UploadFile | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    image_data = await file.read()
    selfie_data = await selfie.read() if selfie else None

    provider = get_face_liveness_provider()
    if isinstance(provider, DojahProvider):
        result = await provider.verify_face(image_data, selfie_data)
    else:
        result = await provider.verify_liveness(image_data)

    await _write_verification(
        user.id, "face", result.get("provider"), result.get("reference"),
        result.get("verified", False), session,
    )
    await _write_audit(
        user.id, "user.face_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}', session,
    )
    await session.flush()
    return {"verified": result.get("verified", False)}


@router.post("/verify-bank")
async def verify_bank(
    body: VerifyBankRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    provider = get_identity_provider()
    result = await provider.verify_bank_account(body.account_number, body.bank_code)

    await _write_verification(
        user.id, "bank", result.get("provider"), result.get("reference"),
        result.get("verified", False), session,
    )
    await _write_audit(
        user.id, "user.bank_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}}}', session,
    )
    await session.flush()
    return {"verified": result.get("verified", False), "reference": result.get("reference")}


@router.post("/verify-document")
async def verify_document(
    document_type: str,
    file: UploadFile,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    valid_types = {"voter_id", "passport", "drivers_license", "international_passport"}
    if document_type not in valid_types:
        from fastapi import HTTPException
        raise HTTPException(status_code=400, detail=f"Invalid document type. Must be one of: {valid_types}")

    image_data = await file.read()
    provider = get_identity_provider()

    if isinstance(provider, DojahProvider):
        result = await provider.verify_document(document_type, image_data)
    else:
        result = {"verified": False, "provider": "console", "reference": None}

    await _write_verification(
        user.id, "nin", result.get("provider"), result.get("reference"),
        result.get("verified", False), session,
    )
    await _write_audit(
        user.id, "user.document_verification",
        f'{{"verified": {str(result.get("verified", False)).lower()}, "type": "{document_type}"}}', session,
    )
    await session.flush()
    return {"verified": result.get("verified", False)}


@router.post("/aml-screen")
async def aml_screening(
    body: AMLScreeningRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    provider = get_identity_provider()

    if isinstance(provider, DojahProvider):
        result = await provider.aml_screening(body.first_name, body.last_name)
    else:
        result = {"flagged": False, "hits": [], "provider": "console"}

    await _write_audit(
        user.id, "user.aml_screening",
        f'{{"flagged": {str(result.get("flagged", False)).lower()}, "hits": {len(result.get("hits", []))}}}',
        session,
    )
    await session.flush()
    return {"flagged": result.get("flagged", False), "hits": result.get("hits", [])}
