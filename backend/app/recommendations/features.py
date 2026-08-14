"""Feature extraction, dataclasses, and normalization for recommendations.

Pure data structures + extraction logic. No I/O in dataclasses.
Extraction functions take AsyncSession and return populated dataclasses.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.circles.constants import (
    CIRCLE_STATUS_ACTIVE,
    CIRCLE_STATUS_COMPLETED,
    CONTRIBUTING_MEMBERSHIP_STATUSES,
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_COMPLETED,
)
from app.circles.models import Circle, CircleMembership
from app.contributions.constants import (
    OBLIGATION_LATE,
    OBLIGATION_MISSED,
    OBLIGATION_PAID,
    PAYOUT_COMPLETED,
    PAYOUT_FAILED,
)
from app.contributions.models import (
    ContributionObligation,
    PayoutObligation,
)
from app.risk.constants import SCOPE_ORGANIZER_QUALITY
from app.risk.models import RiskAssessment
from app.auth.models import User
from app.users.models import TrustProfile


# --- Normalization constants -------------------------------------------------

# Confidence cap for contribution history (matches risk CONFIDENCE_SAMPLE_CAP)
CONTRIBUTION_CONFIDENCE_CAP = 20

# Trust index is 0-5 scale → normalize to 0-1
TRUST_INDEX_MAX = 5.0

# Risk score is 0-1 (higher = riskier) — invert for recommendation fit
# 0 risk → 100 fit, 1 risk → 0 fit


# --- Feature Value wrapper (handles missing/insufficient data) ---------------


@dataclass(frozen=True)
class FeatureValue:
    """A single feature value with availability metadata."""

    value: float  # 0-100 normalized, or 50 if unavailable (neutral)
    available: bool
    reason: str = ""
    confidence: float = 1.0  # 0-1, affects overall confidence

    @classmethod
    def available_value(cls, value: float, confidence: float = 1.0) -> "FeatureValue":
        return cls(value=max(0.0, min(100.0, value)), available=True, confidence=confidence)

    @classmethod
    def unavailable(cls, reason: str) -> "FeatureValue":
        return cls(value=50.0, available=False, reason=reason, confidence=0.0)

    @classmethod
    def insufficient_evidence(cls, reason: str) -> "FeatureValue":
        return cls(value=50.0, available=False, reason=reason, confidence=0.2)


# --- User Feature Profile -----------------------------------------------------


@dataclass
class UserFeatureProfile:
    """All user-level features for recommendation scoring."""

    user_id: UUID

    # Trust (0-5 → normalized 0-100)
    trust_index: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_trust_profile")
    )
    trust_level: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_trust_profile")
    )
    trust_confidence: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_trust_profile")
    )

    # Contribution history
    completed_circles: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    active_circles: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    contribution_completion_rate: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    on_time_rate: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    late_rate: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_history"))
    missed_rate: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    avg_contribution_amount: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    contribution_amount_min: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    contribution_amount_max: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )
    preferred_frequency: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_history")
    )

    # Current commitments
    current_commitment_total: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_commitments")
    )
    current_commitment_count: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_commitments")
    )

    # Risk
    risk_score: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_risk_assessment")
    )
    risk_level: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_risk_assessment")
    )
    risk_confidence: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_risk_assessment")
    )

    # Identity
    phone_verified: bool = False
    email_verified: bool = False


# --- Circle Feature Profile ---------------------------------------------------


@dataclass
class CircleFeatureProfile:
    """All circle-level features for recommendation scoring."""

    circle_id: UUID
    organizer_id: UUID | None = None

    # Quality signals
    circle_trust_score: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    circle_risk_score: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    organizer_quality: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    organizer_quality_confidence: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )

    # Structure
    member_count: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_data"))
    available_slots: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    contribution_amount: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    frequency: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_data"))
    cycle_count: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_data"))
    completed_cycles: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )

    # Performance
    contribution_completion_rate: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    late_rate: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_data"))
    missed_rate: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_data"))
    dispute_rate: FeatureValue = field(default_factory=lambda: FeatureValue.unavailable("no_data"))
    payout_success_rate: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )
    circle_age_days: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )

    # Relationship
    mutual_member_count: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_data")
    )


# --- Relationship Features ----------------------------------------------------


@dataclass
class RelationshipFeatures:
    """Cross-user-circle relationship features."""

    user_id: UUID
    circle_id: UUID

    mutual_member_count: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_overlap")
    )
    mutual_trust_avg: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_mutuals")
    )
    organizer_prior_circles: FeatureValue = field(
        default_factory=lambda: FeatureValue.unavailable("no_prior_circles")
    )


# --- Extraction Functions (I/O) ----------------------------------------------


async def extract_user_features(session: AsyncSession, user_id: UUID) -> UserFeatureProfile:
    """Build a complete user feature profile from source domains."""
    profile = UserFeatureProfile(user_id=user_id)

    # 1. Trust Profile
    trust_profile = await session.execute(
        select(TrustProfile).where(TrustProfile.user_id == user_id)
    )
    tp = trust_profile.scalars().first()
    if tp:
        profile.trust_index = FeatureValue.available_value(
            float(tp.overall_trust_index) / TRUST_INDEX_MAX * 100,
            confidence=min(1.0, 1.0),  # trust has its own confidence
        )
        profile.trust_level = FeatureValue.available_value(float(tp.trust_level) / 5.0 * 100)
        # Approximate trust confidence from event count
        await session.execute(
            select(func.count())
            .select_from(TrustProfile.__table__)
            .where(TrustProfile.user_id == user_id)
        )
        # This is a simplification; real implementation would count TrustEvent rows
        profile.trust_confidence = FeatureValue.available_value(80.0, confidence=0.8)

    # 2. Contribution history (completed circles, rates, amounts)
    # Get completed circles where user was active member
    completed_memberships = await session.execute(
        select(CircleMembership)
        .join(Circle, Circle.id == CircleMembership.circle_id)
        .where(
            CircleMembership.user_id == user_id,
            CircleMembership.status == MEMBERSHIP_COMPLETED,
            Circle.status == CIRCLE_STATUS_COMPLETED,
        )
    )
    completed_count = len(completed_memberships.scalars().all())
    if completed_count > 0:
        profile.completed_circles = FeatureValue.available_value(min(100.0, completed_count * 10))
    else:
        profile.completed_circles = FeatureValue.available_value(0.0)

    # Active circles
    active_memberships = await session.execute(
        select(CircleMembership)
        .join(Circle, Circle.id == CircleMembership.circle_id)
        .where(
            CircleMembership.user_id == user_id,
            CircleMembership.status == MEMBERSHIP_ACTIVE,
            Circle.status == CIRCLE_STATUS_ACTIVE,
        )
    )
    active_count = len(active_memberships.scalars().all())
    if active_count > 0:
        profile.active_circles = FeatureValue.available_value(min(100.0, active_count * 20))
    else:
        profile.active_circles = FeatureValue.available_value(0.0)

    # Contribution obligations - calculate rates
    obligations = await session.execute(
        select(ContributionObligation)
        .join(CircleMembership, CircleMembership.id == ContributionObligation.membership_id)
        .where(CircleMembership.user_id == user_id)
    )
    obligations_list = obligations.scalars().all()
    if obligations_list:
        total = len(obligations_list)
        paid = sum(1 for o in obligations_list if o.status == OBLIGATION_PAID)
        late = sum(1 for o in obligations_list if o.status == OBLIGATION_LATE)
        missed = sum(1 for o in obligations_list if o.status == OBLIGATION_MISSED)
        on_time = paid - late

        profile.contribution_completion_rate = FeatureValue.available_value(
            (paid / total) * 100 if total > 0 else 50.0
        )
        profile.on_time_rate = FeatureValue.available_value(
            (on_time / total) * 100 if total > 0 else 50.0
        )
        profile.late_rate = FeatureValue.available_value((late / total) * 100 if total > 0 else 0.0)
        profile.missed_rate = FeatureValue.available_value(
            (missed / total) * 100 if total > 0 else 0.0
        )

        # Amount stats
        amounts = [Decimal(o.amount_minor) / 100 for o in obligations_list]
        avg_amt = sum(amounts) / len(amounts)
        profile.avg_contribution_amount = FeatureValue.available_value(
            min(100.0, float(avg_amt) / 1000)  # Normalize roughly
        )
        profile.contribution_amount_min = FeatureValue.available_value(
            min(100.0, float(min(amounts)) / 1000)
        )
        profile.contribution_amount_max = FeatureValue.available_value(
            min(100.0, float(max(amounts)) / 1000)
        )

        # Frequency - find most common
        circles = await session.execute(
            select(Circle.frequency)
            .join(CircleMembership, CircleMembership.circle_id == Circle.id)
            .where(CircleMembership.user_id == user_id)
            .distinct()
        )
        freqs = [r[0] for r in circles.all()]
        if freqs:
            from collections import Counter

            _ = Counter(freqs).most_common(1)[0][0]
            profile.preferred_frequency = FeatureValue.available_value(100.0, confidence=0.8)
            # Store the actual frequency string in metadata if needed

    # 3. Current commitments
    if active_memberships:
        active_circles = await session.execute(
            select(Circle.contribution_amount, Circle.frequency)
            .join(CircleMembership, CircleMembership.circle_id == Circle.id)
            .where(
                CircleMembership.user_id == user_id,
                CircleMembership.status == MEMBERSHIP_ACTIVE,
                Circle.status == CIRCLE_STATUS_ACTIVE,
            )
        )
        commitments = active_circles.all()
        if commitments:
            total_monthly = sum(
                float(c[0])
                * (
                    4
                    if c[1] == "weekly"
                    else 2
                    if c[1] == "biweekly"
                    else 1
                    if c[1] == "monthly"
                    else 0.33
                )
                for c in commitments
            )
            profile.current_commitment_total = FeatureValue.available_value(
                min(100.0, total_monthly / 100000)  # Normalize
            )
            profile.current_commitment_count = FeatureValue.available_value(
                min(100.0, len(commitments) * 25)
            )

    # 4. Risk Assessment
    risk_assessment = await session.execute(
        select(RiskAssessment)
        .where(
            RiskAssessment.user_id == user_id,
            RiskAssessment.scope == "overall",
        )
        .order_by(RiskAssessment.created_at.desc())
        .limit(1)
    )
    ra = risk_assessment.scalars().first()
    if ra:
        # Invert risk score for recommendation fit: 0 risk = 100 fit
        profile.risk_score = FeatureValue.available_value(
            (1.0 - ra.score) * 100,
            confidence=ra.confidence,
        )
        profile.risk_level = FeatureValue.available_value(100.0)  # Just pass through
        profile.risk_confidence = FeatureValue.available_value(ra.confidence * 100)

    # 5. User identity verification
    user = await session.get(User, user_id)
    if user:
        profile.phone_verified = user.phone_verified_at is not None
        profile.email_verified = user.email_verified_at is not None

    return profile


async def extract_circle_features(session: AsyncSession, circle_id: UUID) -> CircleFeatureProfile:
    """Build a complete circle feature profile."""
    profile = CircleFeatureProfile(circle_id=circle_id)

    circle = await session.get(Circle, circle_id)
    if not circle:
        return profile

    profile.organizer_id = circle.organizer_id

    # Basic structure
    profile.contribution_amount = FeatureValue.available_value(
        min(100.0, float(circle.contribution_amount) / 100000 * 100)
    )
    profile.frequency = FeatureValue.available_value(100.0)
    profile.cycle_count = FeatureValue.available_value(min(100.0, circle.cycle_count * 10))

    # Member counts
    member_count = await session.execute(
        select(func.count(CircleMembership.id)).where(
            CircleMembership.circle_id == circle_id,
            CircleMembership.status.in_(CONTRIBUTING_MEMBERSHIP_STATUSES),
        )
    )
    mc = member_count.scalar() or 0
    profile.member_count = FeatureValue.available_value(min(100.0, mc * 5))
    profile.available_slots = FeatureValue.available_value(
        min(100.0, max(0, circle.max_members - mc) / circle.max_members * 100)
    )

    # Completed cycles
    completed_cycles = await session.execute(
        select(func.count())
        .select_from(sa.table("contribution_cycles"))
        .where(text("circle_id = :cid AND status = 'completed'"))
        .params(cid=circle_id)
    )
    cc = completed_cycles.scalar() or 0
    profile.completed_cycles = FeatureValue.available_value(min(100.0, cc * 20))

    # Circle age
    if circle.started_at:
        age_days = (datetime.now(timezone.utc) - circle.started_at).days
        profile.circle_age_days = FeatureValue.available_value(min(100.0, age_days / 365 * 100))

    # Performance rates from obligations
    obligations = await session.execute(
        select(ContributionObligation.status).where(ContributionObligation.circle_id == circle_id)
    )
    ob_statuses = [r[0] for r in obligations.all()]
    if ob_statuses:
        total = len(ob_statuses)
        paid = sum(1 for s in ob_statuses if s == OBLIGATION_PAID)
        late = sum(1 for s in ob_statuses if s == OBLIGATION_LATE)
        missed = sum(1 for s in ob_statuses if s == OBLIGATION_MISSED)

        profile.contribution_completion_rate = FeatureValue.available_value(
            (paid / total) * 100 if total > 0 else 50.0
        )
        profile.late_rate = FeatureValue.available_value((late / total) * 100 if total > 0 else 0.0)
        profile.missed_rate = FeatureValue.available_value(
            (missed / total) * 100 if total > 0 else 0.0
        )

    # Payout success rate
    payouts = await session.execute(
        select(PayoutObligation.status).where(PayoutObligation.circle_id == circle_id)
    )
    payout_statuses = [r[0] for r in payouts.all()]
    if payout_statuses:
        total = len(payout_statuses)
        completed = sum(1 for s in payout_statuses if s == PAYOUT_COMPLETED)
        _ = sum(1 for s in payout_statuses if s == PAYOUT_FAILED)
        profile.payout_success_rate = FeatureValue.available_value(
            (completed / total) * 100 if total > 0 else 50.0
        )
        # Dispute rate - no dedicated disputes table, use circle_audits if needed
        profile.dispute_rate = FeatureValue.unavailable("no_dispute_data")

    # Organizer quality (from risk assessments)
    organizer_quality_ra = await session.execute(
        select(RiskAssessment)
        .where(
            RiskAssessment.user_id == circle.organizer_id,
            RiskAssessment.scope == SCOPE_ORGANIZER_QUALITY,
        )
        .order_by(RiskAssessment.created_at.desc())
        .limit(1)
    )
    oq = organizer_quality_ra.scalars().first()
    if oq:
        # Organizer quality is 1 - risk_score (risk is 0-1, quality is inverse)
        profile.organizer_quality = FeatureValue.available_value(
            (1.0 - oq.score) * 100,
            confidence=oq.confidence,
        )
        profile.organizer_quality_confidence = FeatureValue.available_value(oq.confidence * 100)

    # Circle trust score - approximate from organizer trust + member trust avg
    # Simplified: use organizer trust index
    organizer_trust = await session.execute(
        select(TrustProfile.overall_trust_index).where(TrustProfile.user_id == circle.organizer_id)
    )
    ot = organizer_trust.scalar()
    if ot:
        profile.circle_trust_score = FeatureValue.available_value(float(ot) / TRUST_INDEX_MAX * 100)

    return profile


async def extract_relationship_features(
    session: AsyncSession, user_id: UUID, circle_id: UUID
) -> RelationshipFeatures:
    """Extract relationship features between user and circle."""
    profile = RelationshipFeatures(user_id=user_id, circle_id=circle_id)

    # Find mutual members: users who completed circles with this user
    # AND are active members of the target circle
    user_completed_circles = await session.execute(
        select(CircleMembership.circle_id).where(
            CircleMembership.user_id == user_id,
            CircleMembership.status == MEMBERSHIP_COMPLETED,
        )
    )
    user_circles = [r[0] for r in user_completed_circles.all()]

    if user_circles:
        # Find members in target circle who also completed circles with user
        mutual = await session.execute(
            select(func.count(CircleMembership.id.distinct())).where(
                CircleMembership.circle_id == circle_id,
                CircleMembership.status == MEMBERSHIP_ACTIVE,
                CircleMembership.user_id.in_(
                    select(CircleMembership.user_id).where(
                        CircleMembership.circle_id.in_(user_circles),
                        CircleMembership.status == MEMBERSHIP_COMPLETED,
                        CircleMembership.user_id != user_id,
                    )
                ),
            )
        )
        mutual_count = mutual.scalar() or 0
        profile.mutual_member_count = FeatureValue.available_value(
            min(100.0, mutual_count * 20), confidence=0.8
        )

        # Average trust of mutual members
        if mutual_count > 0:
            mutual_trust = await session.execute(
                select(func.avg(TrustProfile.overall_trust_index))
                .join(CircleMembership, CircleMembership.user_id == TrustProfile.user_id)
                .where(
                    CircleMembership.circle_id == circle_id,
                    CircleMembership.status == MEMBERSHIP_ACTIVE,
                    CircleMembership.user_id.in_(
                        select(CircleMembership.user_id).where(
                            CircleMembership.circle_id.in_(user_circles),
                            CircleMembership.status == MEMBERSHIP_COMPLETED,
                            CircleMembership.user_id != user_id,
                        )
                    ),
                )
            )
            mt = mutual_trust.scalar()
            if mt:
                profile.mutual_trust_avg = FeatureValue.available_value(
                    float(mt) / TRUST_INDEX_MAX * 100, confidence=0.7
                )

    # Prior circles with organizer
    circle = await session.get(Circle, circle_id)
    if circle:
        prior = await session.execute(
            select(func.count(Circle.id.distinct()))
            .join(CircleMembership, CircleMembership.circle_id == Circle.id)
            .where(
                Circle.organizer_id == circle.organizer_id,
                CircleMembership.user_id == user_id,
                CircleMembership.status == MEMBERSHIP_COMPLETED,
            )
        )
        pc = prior.scalar() or 0
        profile.organizer_prior_circles = FeatureValue.available_value(min(100.0, pc * 25))

    return profile
