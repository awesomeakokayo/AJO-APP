"""Recommendation Engine persistence models.

Versioned policies, recommendation snapshots, and user feedback.
"""

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class RecommendationPolicy(Base):
    """Versioned ranking policy — single source of truth for weights and thresholds."""

    __tablename__ = "recommendation_policies"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    version = Column(String(24), nullable=False, unique=True)
    is_active = Column(Boolean(), nullable=False, server_default=sa.text("true"))
    weights = Column(JSONB(), nullable=False, server_default=sa.text("'{}'"))
    max_results = Column(Integer(), nullable=False, server_default="10")
    candidate_pool_size = Column(Integer(), nullable=False, server_default="500")
    max_per_organizer = Column(Integer(), nullable=False, server_default="2")
    freshness_minutes = Column(Integer(), nullable=False, server_default="30")
    min_confidence_threshold = Column(Float(), nullable=False, server_default="0.3")
    diversity_enabled = Column(Boolean(), nullable=False, server_default=sa.text("true"))
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_by = Column(UUID(as_uuid=True), nullable=True)

    __table_args__ = (UniqueConstraint("version", name="uq_recommendation_policy_version"),)


class Recommendation(Base):
    """Persisted recommendation snapshot for audit/history.

    One row per (user, circle, policy_version). Updated in-place when the
    same policy re-ranks; older policy versions remain for audit.
    """

    __tablename__ = "recommendations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    match_score = Column(SmallInteger(), nullable=False)
    confidence = Column(SmallInteger(), nullable=False)
    rank = Column(SmallInteger(), nullable=False)
    policy_version = Column(String(24), nullable=False)
    reason_codes = Column(JSONB(), nullable=False, server_default=sa.text("'[]'"))
    feature_snapshot_hash = Column(String(64), nullable=True)
    generated_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("match_score >= 0 AND match_score <= 100", name="ck_match_score_range"),
        CheckConstraint("confidence >= 0 AND confidence <= 100", name="ck_confidence_range"),
        UniqueConstraint(
            "user_id", "circle_id", "policy_version", name="uq_recommendation_user_circle_policy"
        ),
        Index("ix_recommendations_user_generated", "user_id", "generated_at", "expires_at"),
    )


class RecommendationFeedback(Base):
    """User feedback on a recommendation (viewed, opened, applied, joined, dismissed, hidden)."""

    __tablename__ = "recommendation_feedback"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recommendation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("recommendations.id", ondelete="SET NULL"),
        nullable=True,
    )
    feedback_type = Column(String(20), nullable=False)
    reason = Column(String(40), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)

    __table_args__ = (
        Index("ix_recommendation_feedback_user_circle", "user_id", "circle_id", "created_at"),
    )
