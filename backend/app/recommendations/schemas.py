"""Pydantic schemas for Recommendation Engine API."""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field, validator


class RecommendationItem(BaseModel):
    """Single recommended circle in the list response."""

    circle_id: UUID
    match_score: int = Field(ge=0, le=100)
    confidence: int = Field(ge=0, le=100)
    risk_level: str
    contribution_amount: str  # Decimal as string for precision
    frequency: str
    available_slots: int
    why_recommended: list[str]

    class Config:
        from_attributes = True


class RecommendationListResponse(BaseModel):
    """Response for GET /recommendations/circles."""

    items: list[RecommendationItem]
    policy_version: str
    generated_at: datetime


class RecommendationDetailResponse(BaseModel):
    """Response for GET /recommendations/circles/{circle_id}."""

    circle_id: UUID
    match_score: int = Field(ge=0, le=100)
    confidence: int = Field(ge=0, le=100)
    risk_level: str
    contribution_amount: str
    frequency: str
    available_slots: int
    why_recommended: list[str]
    concerns: list[str] = []
    circle_name: str
    circle_type: str
    circle_status: str
    organizer_quality: Optional[int] = None
    mutual_connections: int = 0
    policy_version: str
    generated_at: datetime
    expires_at: Optional[datetime] = None


class FeedbackRequest(BaseModel):
    """Request body for POST /recommendations/feedback."""

    circle_id: UUID
    feedback_type: str
    reason: Optional[str] = None

    @validator("feedback_type")
    def validate_feedback_type(cls, v: str) -> str:
        allowed = {"viewed", "opened", "applied", "joined", "dismissed", "hidden"}
        if v not in allowed:
            raise ValueError(f"feedback_type must be one of {allowed}")
        return v


class FeedbackResponse(BaseModel):
    """Response for feedback submission."""

    success: bool
    message: str


class RecommendationPolicyCreate(BaseModel):
    """Admin request to create/update a recommendation policy."""

    version: str = Field(..., min_length=1, max_length=24)
    weights: dict[str, float]
    max_results: int = Field(default=10, ge=1, le=100)
    candidate_pool_size: int = Field(default=500, ge=10, le=5000)
    max_per_organizer: int = Field(default=2, ge=1, le=10)
    freshness_minutes: int = Field(default=30, ge=1, le=1440)
    min_confidence_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    diversity_enabled: bool = True

    @validator("weights")
    def validate_weights(cls, v: dict[str, float]) -> dict[str, float]:
        required = {
            "contribution_fit",
            "commitment_fit",
            "schedule_fit",
            "trust_fit",
            "risk_fit",
            "organizer_quality_fit",
            "circle_quality_fit",
            "mutual_member_fit",
        }
        if set(v.keys()) != required:
            raise ValueError(f"weights must contain exactly these keys: {required}")
        total = sum(v.values())
        if abs(total - 1.0) > 0.001:
            raise ValueError("weights must sum to 1.0")
        return v


class RecommendationPolicyResponse(BaseModel):
    """Admin response for policy."""

    id: UUID
    version: str
    is_active: bool
    weights: dict[str, float]
    max_results: int
    candidate_pool_size: int
    max_per_organizer: int
    freshness_minutes: int
    min_confidence_threshold: float
    diversity_enabled: bool
    created_at: datetime
    created_by: Optional[UUID] = None

    class Config:
        from_attributes = True
