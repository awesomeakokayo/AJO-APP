import uuid
from datetime import datetime

from pydantic import BaseModel


class UserPreferencesResponse(BaseModel):
    email_notifications: bool
    sms_notifications: bool
    push_notifications: bool
    marketing_opt_in: bool


class UserPreferencesUpdate(BaseModel):
    email_notifications: bool | None = None
    sms_notifications: bool | None = None
    push_notifications: bool | None = None
    marketing_opt_in: bool | None = None


class TrustProfileResponse(BaseModel):
    identity_confidence: float
    contribution_reliability: float
    community_rating: float
    organizer_rating: float
    financial_stability: float
    overall_trust_index: float
    trust_level: int
    last_recalculated_at: datetime | None


class UserProfileResponse(BaseModel):
    id: uuid.UUID
    full_name: str
    phone: str
    # Phone-first accounts may have no email until they add one in Settings.
    email: str | None
    phone_verified_at: datetime | None
    email_verified_at: datetime | None
    status: str
    trust_level: int
    created_at: datetime


class PublicProfileResponse(BaseModel):
    user_id: uuid.UUID
    full_name: str
    trust_level: int
    status: str
    member_since: str
