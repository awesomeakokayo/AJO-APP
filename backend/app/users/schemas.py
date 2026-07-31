import uuid
from datetime import datetime

from pydantic import BaseModel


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
    email: str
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
