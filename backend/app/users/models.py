import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base


class TrustProfile(Base):
    __tablename__ = "trust_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    identity_confidence = Column(Float, nullable=False, default=0.0)
    contribution_reliability = Column(Float, nullable=False, default=0.0)
    community_rating = Column(Float, nullable=False, default=0.0)
    organizer_rating = Column(Float, nullable=False, default=0.0)
    financial_stability = Column(Float, nullable=False, default=0.0)
    overall_trust_index = Column(Float, nullable=False, default=0.0)
    trust_level = Column(Integer, nullable=False, default=0)
    last_recalculated_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="trust_profile")

    __table_args__ = (
        CheckConstraint("trust_level >= 0 AND trust_level <= 5", name="ck_trust_level_range"),
        CheckConstraint(
            "identity_confidence >= 0.0 AND identity_confidence <= 1.0",
            name="ck_identity_confidence_range",
        ),
    )


class TrustEvent(Base):
    __tablename__ = "trust_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type = Column(String(100), nullable=False)
    direction = Column(Enum("increase", "decrease", name="trust_direction"), nullable=False)
    weight = Column(Float, nullable=False, default=0.0)
    reason = Column(Text, nullable=True)
    related_entity_ref = Column(String(255), nullable=True)
    # Enriched fields (migration 0002): versioned envelope + score delta trail.
    event_version = Column(Integer, nullable=False, default=1)
    previous_score = Column(Float, nullable=True)
    new_score = Column(Float, nullable=True)
    source = Column(String(100), nullable=True)
    correlation_id = Column(String(100), nullable=True, index=True)
    occurred_at = Column(DateTime(timezone=True), nullable=True)
    metadata_ = Column("metadata", Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class SecurityEvent(Base):
    __tablename__ = "security_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type = Column(String(100), nullable=False)
    triggered_step_up = Column(
        Enum("pending", "completed", "bypassed", name="step_up_status"),
        nullable=False,
        default="pending",
    )
    metadata_ = Column("metadata", Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class Role(Base):
    __tablename__ = "roles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(100), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class UserRole(Base):
    __tablename__ = "user_roles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_id = Column(UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), nullable=False)
    assigned_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class UserPreference(Base):
    """"Notification channel + marketing preferences for a user."""

    __tablename__ = "user_preferences"

    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    email_notifications = Column(Boolean, nullable=False, default=True)
    sms_notifications = Column(Boolean, nullable=False, default=True)
    push_notifications = Column(Boolean, nullable=False, default=True)
    marketing_opt_in = Column(Boolean, nullable=False, default=False)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
