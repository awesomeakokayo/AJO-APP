"""Circle persistence models (SQLAlchemy Core table definitions).

Nine tables implement the circles bounded context:
    * circles                 - the ROSCA itself
    * circle_memberships      -- who belongs, in what role/status
    * circle_invitations      -- invite codes for private circles
    * circle_join_requests    -- public/private join requests awaiting review
    * circle_rules            -- contribution/payout/policy configuration
    * contribution_schedules  -- per-member contribution due dates
    * circle_activity         -- activity feed rows per circle
    * circle_settings         -- per-circle runtime settings
    * circle_audit            -- audit trail for every state/entity mutation

Every table carries id, created_at (and updated_at where mutable) and
foreign keys back to users; member rows are CASCADE-deleted with their user.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from app.circles.constants import (
    CIRCLE_STATUS_DRAFT,
    CIRCLE_STATUSES,
    CIRCLE_TYPE_PRIVATE,
    CIRCLE_TYPES,
    CONTRIBUTION_FREQUENCIES,
    DEFAULT_CONTRIBUTION_AMOUNT,
    DEFAULT_CURRENCY,
    DEFAULT_FREQUENCY,
    DEFAULT_MAX_MEMBERS,
    DEFAULT_MIN_MEMBERS,
    INVITATION_ACTIVE,
    INVITATION_STATUSES,
    JOIN_REQUEST_REQUESTED,
    JOIN_REQUEST_STATUSES,
    MEMBERSHIP_INVITED,
    MEMBERSHIP_ROLE_MEMBER,
    MEMBERSHIP_ROLES,
    MEMBERSHIP_STATUSES,
    PAYOUT_ORDER_ENTRY,
    PAYOUT_ORDERS,
    SCHEDULE_SCHEDULED,
    SCHEDULE_STATUSES,
)
from app.db.base import Base


def _utcnow():
    return datetime.now(timezone.utc)


def _uuid():
    return uuid.uuid4()


class Circle(Base):
    __tablename__ = "circles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    name = Column(String(80), nullable=False)
    description = Column(Text, nullable=True)
    type = Column(
        Enum(*CIRCLE_TYPES, name="circle_type"), nullable=False, default=CIRCLE_TYPE_PRIVATE
    )
    status = Column(
        Enum(*CIRCLE_STATUSES, name="circle_status"),
        nullable=False,
        default=CIRCLE_STATUS_DRAFT,
        index=True,
    )
    organizer_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    currency = Column(String(3), nullable=False, default=DEFAULT_CURRENCY)
    contribution_amount = Column(
        Numeric(18, 2), nullable=False, default=DEFAULT_CONTRIBUTION_AMOUNT
    )
    frequency = Column(
        Enum(*CONTRIBUTION_FREQUENCIES, name="contribution_frequency"),
        nullable=False,
        default=DEFAULT_FREQUENCY,
    )
    min_members = Column(Integer, nullable=False, default=DEFAULT_MIN_MEMBERS)
    max_members = Column(Integer, nullable=False, default=DEFAULT_MAX_MEMBERS)
    payout_order = Column(
        Enum(*PAYOUT_ORDERS, name="payout_order"), nullable=False, default=PAYOUT_ORDER_ENTRY
    )
    # Snapshot of the rules edition that members submitted to at formation.
    rules_version = Column(Integer, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    trust_minimum = Column(Integer, nullable=False, default=0)
    settings = Column("settings_ref", UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        CheckConstraint("min_members <= max_members", name="ck_circles_min_le_max"),
        CheckConstraint("min_members >= 2", name="ck_circles_min_members_floor"),
        CheckConstraint("max_members <= 500", name="ck_circles_max_members_ceiling"),
        CheckConstraint("trust_minimum >= 0", name="ck_circles_trust_minimum"),
        Index("ix_circles_organizer_status", "organizer_id", "status"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Circle {self.id} status={self.status}>"


class CircleMembership(Base):
    __tablename__ = "circle_memberships"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(
        Enum(*MEMBERSHIP_ROLES, name="circle_member_role"),
        nullable=False,
        default=MEMBERSHIP_ROLE_MEMBER,
    )
    status = Column(
        Enum(*MEMBERSHIP_STATUSES, name="circle_member_status"),
        nullable=False,
        default=MEMBERSHIP_INVITED,
        index=True,
    )
    joined_at = Column(DateTime(timezone=True), nullable=True)
    contributed_cycles = Column(Integer, nullable=False, default=0)
    payout_received_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("circle_id", "user_id", name="uq_membership_circle_user"),
        CheckConstraint("contributed_cycles >= 0", name="ck_membership_contributed_cycles"),
        CheckConstraint("payout_received_count >= 0", name="ck_membership_payout_received_count"),
        Index("ix_membership_status_circle", "circle_id", "status"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Membership {self.id} user={self.user_id} status={self.status}>"


class CircleInvitation(Base):
    __tablename__ = "circle_invitations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    inviter_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    invitee_email = Column(String(255), nullable=True, index=True)
    # Target user, set once the invitation is redeemed.
    invitee_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    code = Column(String(8), nullable=False, unique=True, index=True)
    status = Column(
        Enum(*INVITATION_STATUSES, name="circle_invitation_status"),
        nullable=False,
        default=INVITATION_ACTIVE,
        index=True,
    )
    expires_at = Column(DateTime(timezone=True), nullable=False)
    redeemed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Invitation {self.code} status={self.status}>"


class CircleJoinRequest(Base):
    __tablename__ = "circle_join_requests"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = Column(
        Enum(*JOIN_REQUEST_STATUSES, name="circle_join_request_status"),
        nullable=False,
        default=JOIN_REQUEST_REQUESTED,
        index=True,
    )
    message = Column(Text, nullable=True)
    decided_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (UniqueConstraint("circle_id", "user_id", name="uq_join_request_circle_user"),)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<JoinRequest {self.id} status={self.status}>"


class CircleRules(Base):
    __tablename__ = "circle_rules"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version = Column(Integer, nullable=False, default=1)
    contribution_amount = Column(Numeric(18, 2), nullable=False)
    frequency = Column(
        Enum(*CONTRIBUTION_FREQUENCIES, name="contribution_frequency"), nullable=False
    )
    payout_order = Column(Enum(*PAYOUT_ORDERS, name="payout_order"), nullable=False)
    payout_after_cycles = Column(Integer, nullable=False, default=1)
    auto_withdraw = Column(Boolean, nullable=False, default=False)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        UniqueConstraint("circle_id", "version", name="uq_circle_rules_circle_version"),
        CheckConstraint("payout_after_cycles >= 1", name="ck_rules_payout_after_cycles"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Rules circle={self.circle_id} v{self.version}>"


class ContributionSchedule(Base):
    __tablename__ = "contribution_schedules"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    membership_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circle_memberships.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle = Column(Integer, nullable=False)
    due_date = Column(DateTime(timezone=True), nullable=False, index=True)
    amount = Column(Numeric(18, 2), nullable=False)
    status = Column(
        Enum(*SCHEDULE_STATUSES, name="contribution_schedule_status"),
        nullable=False,
        default=SCHEDULE_SCHEDULED,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("membership_id", "cycle", name="uq_schedule_membership_cycle"),
        CheckConstraint("cycle >= 1", name="ck_schedule_cycle"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Schedule m={self.membership_id} cycle={self.cycle} {self.status}>"


class CircleActivity(Base):
    __tablename__ = "circle_activities"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    activity_type = Column(String(80), nullable=False, index=True)
    message = Column(String(500), nullable=False)
    metadata_ = Column("details", Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (Index("ix_activity_circle_created", "circle_id", "created_at"),)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Activity {self.activity_type}>"


class CircleSettings(Base):
    __tablename__ = "circle_settings"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    notify_on_join_request = Column(Boolean, nullable=False, default=True)
    require_organizer_payout_approval = Column(Boolean, nullable=False, default=False)
    auto_approve_join_requests = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Settings circle={self.circle_id}>"


class CircleAudit(Base):
    __tablename__ = "circle_audits"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True), ForeignKey("circles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    action = Column(String(100), nullable=False, index=True)
    entity_type = Column(String(80), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=True)
    reason = Column(String(500), nullable=True)
    details = Column(Text, nullable=True)
    correlation_id = Column(String(100), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (Index("ix_circle_audits_circle_created", "circle_id", "created_at"),)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Audit {self.action} circle={self.circle_id}>"
