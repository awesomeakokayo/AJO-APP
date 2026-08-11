from fastapi import APIRouter, Depends, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user
from app.auth.models import User
from app.auth import service_identity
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


class AMLScreeningRequest(BaseModel):
    first_name: str = Field(..., min_length=1)
    last_name: str = Field(..., min_length=1)


@router.post("/verify-nin")
async def verify_nin(
    body: VerifyNINRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await service_identity.verify_nin(session, user, body.nin)


@router.post("/verify-bvn")
async def verify_bvn(
    body: VerifyBVNRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await service_identity.verify_bvn(session, user, body.bvn, body.account_number)


@router.post("/verify-bank")
async def verify_bank(
    body: VerifyBankRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await service_identity.verify_bank_account(
        session, user, body.account_number, body.bank_code
    )


@router.post("/verify-face")
async def verify_face(
    file: UploadFile,
    selfie: UploadFile | None = None,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    image_data = await file.read()
    selfie_data = await selfie.read() if selfie else None
    return await service_identity.verify_face(session, user, image_data, selfie_data)


@router.post("/verify-document")
async def verify_document(
    document_type: str,
    file: UploadFile,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    image_data = await file.read()
    return await service_identity.verify_document(session, user, document_type, image_data)


@router.post("/aml-screen")
async def aml_screening(
    body: AMLScreeningRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    return await service_identity.aml_screening(session, user, body.first_name, body.last_name)
