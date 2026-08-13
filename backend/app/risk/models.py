"""SQLAlchemy models for the risk domain."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class RiskPolicyVersion(Base):
    """A versioned scoring policy snapshot.

    The factors column stores the active weight vector / thresholds as JSON
    text for auditability; the engine itself is deterministic Python code, this
    row is only a human-auditable record of what was in force.
    """

    __tablename__ = "risk_policy_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    version = Column(String(24), nullable=False, unique=True)
    is_active = Column(Boolean, nullable=False, default=True)
    factors = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    created_by = Column(UUID(as_uuid=True), nullable=True)


class RiskAssessment(Base):
    """A single, immutable snapshot of a user's risk in one scope."""

    __tablename__ = "risk_assessments"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    scope = Column(String(40), nullable=False, index=True)
    risk_level = Column(String(16), nullable=False)
    score = Column(Float, nullable=False)
    policy_version = Column(String(24), nullable=False)
    factors = Column(Text, nullable=False)
    sample_size = Column(Integer, nullable=False, default=0)
    confidence = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "scope", "policy_version", name="uq_risk_assessment_user_scope_version"
        ),
        CheckConstraint(
            "risk_level IN ('low','medium','high','critical')",
            name="ck_risk_level",
        ),
        CheckConstraint("score >= 0.0 AND score <= 1.0", name="ck_risk_score_range"),
        CheckConstraint("confidence >= 0.0 AND confidence <= 1.0", name="ck_risk_confidence_range"),
    )
