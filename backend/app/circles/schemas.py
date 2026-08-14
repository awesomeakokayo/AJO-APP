"""Pydantic schemas for the circles API."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

_MAX_CONTRIBUTION = Decimal("1000000")


# ------------------------------------------------------------------ requests


class CircleCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    circle_type: str = "private"
    # Decimal at the schema boundary: money never rides a float into the
    # domain (M1). Up to 2 decimal places, matching Numeric(18,2).
    contribution_amount: Decimal = Field(..., gt=0, le=_MAX_CONTRIBUTION, decimal_places=2)
    frequency: str = "monthly"
    min_members: int | None = Field(default=None, ge=2, le=100)
    max_members: int | None = Field(default=None, ge=3, le=500)
    payout_order: str = "entry_order"
    trust_minimum: int | None = Field(default=None, ge=0, le=5)
    currency: str = Field(default="NGN", max_length=3)


class CircleEditRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    max_members: int | None = Field(default=None, ge=3, le=500)
    contribution_amount: Decimal | None = Field(
        default=None, gt=0, le=_MAX_CONTRIBUTION, decimal_places=2
    )


class CircleSettingsUpdateRequest(BaseModel):
    notify_on_join_request: bool | None = None
    require_organizer_payout_approval: bool | None = None
    auto_approve_join_requests: bool | None = None


class InvitationGenerateRequest(BaseModel):
    invitee_email: str | None = Field(default=None, max_length=255)


class JoinRequestCreate(BaseModel):
    message: str | None = Field(default=None, max_length=2000)


class JoinDecisionRequest(BaseModel):
    decision: str  # approve | reject | waitlist
    reason: str | None = Field(default=None, max_length=500)


class RulesAcceptRequest(BaseModel):
    accept: bool = True


class ExitRequestCreate(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------ responses


class CircleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    description: str | None
    type: str
    status: str
    organizer_id: UUID
    currency: str
    contribution_amount: Decimal
    frequency: str
    min_members: int
    max_members: int
    payout_order: str
    rules_version: int | None
    started_at: datetime | None
    completed_at: datetime | None
    trust_minimum: int
    created_at: datetime


class MembershipResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    user_id: UUID
    role: str
    status: str
    joined_at: datetime | None
    contributed_cycles: int
    payout_received_count: int
    created_at: datetime


class InvitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    inviter_id: UUID
    invitee_email: str | None
    code: str
    status: str
    expires_at: datetime
    redeemed_at: datetime | None
    created_at: datetime


class JoinRequestResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    user_id: UUID
    status: str
    message: str | None
    decided_by: UUID | None
    decided_at: datetime | None
    created_at: datetime


class RulesResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    version: int
    contribution_amount: Decimal
    frequency: str
    payout_order: str
    payout_after_cycles: int
    auto_withdraw: bool
    created_at: datetime


class ScheduleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    membership_id: UUID
    cycle: int
    due_date: datetime
    amount: Decimal
    status: str


class AuditResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    actor_user_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID | None
    reason: str | None
    details: str | None
    correlation_id: str | None
    created_at: datetime


class ActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    circle_id: UUID
    actor_user_id: UUID | None
    activity_type: str
    message: str
    created_at: datetime


class CircleDetailResponse(CircleResponse):
    memberships: list[MembershipResponse] = []
    rules: RulesResponse | None = None
    pending_join_requests: list[JoinRequestResponse] = []


class PaginatedCircles(BaseModel):
    items: list[CircleResponse]
    total: int = 0


class PaginatedMemberships(BaseModel):
    items: list[MembershipResponse]
    total: int = 0


class MessageResponse(BaseModel):
    detail: str = "ok"
    circle_id: UUID | None = None
    membership_id: UUID | None = None
    invitation_id: UUID | None = None
    join_request_id: UUID | None = None
    code: str | None = None
    data: dict[str, Any] | None = None
