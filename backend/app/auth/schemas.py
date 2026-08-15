import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=255)
    phone: str = Field(..., min_length=7, max_length=20)
    # Phone-first registration: email is optional. Accounts without an email
    # add (and verify) one later from Settings via POST /auth/email.
    email: EmailStr | None = None
    pin: str = Field(..., min_length=4, max_length=6)


class RegisterResponse(BaseModel):
    user_id: uuid.UUID
    full_name: str
    phone: str
    email: str | None
    status: str


class AddEmailRequest(BaseModel):
    email: EmailStr


class AddEmailResponse(BaseModel):
    email: str
    message: str


class VerifyOTPRequest(BaseModel):
    user_id: uuid.UUID
    otp: str = Field(..., min_length=4, max_length=8)


class ResendOTPRequest(BaseModel):
    user_id: uuid.UUID
    verification_type: str = Field(..., pattern="^(phone|email)$")


class LoginRequest(BaseModel):
    identifier: str = Field(..., min_length=1)
    pin: str = Field(..., min_length=4, max_length=6)
    device_fingerprint: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class ChangePinRequest(BaseModel):
    current_pin: str = Field(..., min_length=4, max_length=6)
    new_pin: str = Field(..., min_length=4, max_length=6)


class ResetPinRequest(BaseModel):
    identifier: str = Field(..., min_length=1)


class ResetPinConfirmRequest(BaseModel):
    identifier: str = Field(..., min_length=1)
    otp: str = Field(..., min_length=4, max_length=8)
    new_pin: str = Field(..., min_length=4, max_length=6)


class UserResponse(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str
    email: str | None
    phone_verified_at: datetime | None
    email_verified_at: datetime | None
    status: str
    trust_level: int
    created_at: datetime


class AuditLogResponse(BaseModel):
    id: uuid.UUID
    action: str
    metadata: str | None
    ip_address: str | None
    created_at: datetime
