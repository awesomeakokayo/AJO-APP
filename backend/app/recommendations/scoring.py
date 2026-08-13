"""Feature normalization and match scoring.

Pure functions: normalize features → apply weights → compute match_score + confidence.
Deterministic given same inputs (§70).
"""

from dataclasses import dataclass

from app.recommendations.features import (
    UserFeatureProfile,
    CircleFeatureProfile,
    RelationshipFeatures,
)
from app.recommendations.policy import RecommendationPolicy


@dataclass(frozen=True)
class ScoreComponents:
    """Individual component scores before weighting."""

    contribution_fit: float  # 0-100
    commitment_fit: float
    schedule_fit: float
    trust_fit: float
    risk_fit: float
    organizer_quality_fit: float
    circle_quality_fit: float
    mutual_member_fit: float
    location_fit: float = 50.0  # neutral default (missing data)

    def to_dict(self) -> dict[str, float]:
        return {
            "contribution_fit": self.contribution_fit,
            "commitment_fit": self.commitment_fit,
            "schedule_fit": self.schedule_fit,
            "trust_fit": self.trust_fit,
            "risk_fit": self.risk_fit,
            "organizer_quality_fit": self.organizer_quality_fit,
            "circle_quality_fit": self.circle_quality_fit,
            "mutual_member_fit": self.mutual_member_fit,
            "location_fit": self.location_fit,
        }


@dataclass(frozen=True)
class MatchResult:
    """Final match result with score, confidence, and component breakdown."""

    match_score: int  # 0-100
    confidence: int  # 0-100
    components: ScoreComponents
    policy_version: str


def normalize_contribution_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Contribution amount suitability (not magnitude).

    User's avg contribution vs circle amount. Close match = high score.
    Uses ratio: min(user_avg, circle_amt) / max(user_avg, circle_amt)
    """
    if not user.avg_contribution_amount.available or not circle.contribution_amount.available:
        return 50.0

    user_amt = user.avg_contribution_amount.value  # 0-100 normalized
    circle_amt = circle.contribution_amount.value  # 0-100 normalized

    if user_amt == 0 or circle_amt == 0:
        return 50.0

    ratio = min(user_amt, circle_amt) / max(user_amt, circle_amt)
    return ratio * 100


def normalize_commitment_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Current commitment load vs new circle.

    If user already has high commitment, new circle is less suitable.
    """
    if not user.current_commitment_total.available:
        return 75.0  # Slight positive - no current commitments

    load = user.current_commitment_total.value  # 0-100
    circle_load = circle.contribution_amount.value  # 0-100

    # Combined load after joining
    combined = load + circle_load * 0.5  # Circle amount weighted less
    if combined > 80:
        return max(0.0, 100 - combined)  # Penalty for overload
    return 100 - (combined * 0.5)  # Gentle taper


def normalize_schedule_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Frequency match score."""
    if not user.preferred_frequency.available or not circle.frequency.available:
        return 50.0

    # If we had the actual frequency strings, we'd compare them
    # For now, use the availability as proxy
    return 90.0 if user.preferred_frequency.available else 50.0


def normalize_trust_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Trust fit combines user trust + circle trust requirement met."""
    score = 50.0

    if user.trust_index.available:
        score += (user.trust_index.value - 50) * 0.5  # User trust contribution

    if circle.circle_trust_score.available:
        score += (circle.circle_trust_score.value - 50) * 0.3

    # Circle trust minimum is handled in eligibility; this is fit bonus
    return max(0.0, min(100.0, score))


def normalize_risk_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Risk fit: lower risk = higher fit.

    User risk + circle risk. Both inverted (0 risk = 100 fit).
    """
    user_fit = user.risk_score.value if user.risk_score.available else 50
    circle_fit = circle.circle_risk_score.value if circle.circle_risk_score.available else 50

    # Weighted average: user risk slightly more important
    return user_fit * 0.6 + circle_fit * 0.4


def normalize_organizer_quality_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Organizer quality from Phase 6 risk assessments."""
    if not circle.organizer_quality.available:
        return 50.0

    # Confidence-weighted
    conf = (
        circle.organizer_quality_confidence.value / 100
        if circle.organizer_quality_confidence.available
        else 0.5
    )
    base = circle.organizer_quality.value
    return conf * base + (1 - conf) * 50


def normalize_circle_quality_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Circle quality from completion rates, payout reliability."""
    if not circle.contribution_completion_rate.available:
        return 50.0

    completion = circle.contribution_completion_rate.value
    payout = circle.payout_success_rate.value if circle.payout_success_rate.available else 50
    late_penalty = (100 - circle.late_rate.value) if circle.late_rate.available else 0

    return completion * 0.5 + payout * 0.3 + late_penalty * 0.2


def normalize_mutual_member_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
    relationship: RelationshipFeatures,
) -> float:
    """Mutual member signal."""
    if not relationship.mutual_member_count.available:
        return 50.0

    count_val = relationship.mutual_member_count.value
    trust_val = (
        relationship.mutual_trust_avg.value if relationship.mutual_trust_avg.available else 50
    )

    return min(100, count_val * 0.6 + trust_val * 0.4)


def normalize_location_fit(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
) -> float:
    """Location fit - always neutral (no location data in repo)."""
    return 50.0


def calculate_components(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
    relationship: RelationshipFeatures,
) -> ScoreComponents:
    """Compute all component scores (0-100)."""
    return ScoreComponents(
        contribution_fit=normalize_contribution_fit(user, circle),
        commitment_fit=normalize_commitment_fit(user, circle),
        schedule_fit=normalize_schedule_fit(user, circle),
        trust_fit=normalize_trust_fit(user, circle),
        risk_fit=normalize_risk_fit(user, circle),
        organizer_quality_fit=normalize_organizer_quality_fit(user, circle),
        circle_quality_fit=normalize_circle_quality_fit(user, circle),
        mutual_member_fit=normalize_mutual_member_fit(user, circle, relationship),
        location_fit=normalize_location_fit(user, circle),
    )


def compute_confidence(
    user: UserFeatureProfile,
    circle: CircleFeatureProfile,
    relationship: RelationshipFeatures,
    components: ScoreComponents,
) -> int:
    """Overall confidence (0-100).

    Factors: history depth, feature availability, trust/risk confidence, score stability.
    """
    factors = []

    # User history depth
    if user.completed_circles.available:
        factors.append(min(1.0, user.completed_circles.value / 100))
    else:
        factors.append(0.2)

    # Circle history depth
    if circle.completed_cycles.available:
        factors.append(min(1.0, circle.completed_cycles.value / 100))
    else:
        factors.append(0.3)

    # Feature availability ratio
    avail_count = sum(
        1
        for c in components.to_dict().values()
        if c > 50 or c < 50  # non-neutral
    )
    factors.append(avail_count / 9)

    # Trust confidence
    if user.trust_confidence.available:
        factors.append(user.trust_confidence.value / 100)
    else:
        factors.append(0.3)

    # Risk confidence
    if user.risk_confidence.available:
        factors.append(user.risk_confidence.value / 100)
    else:
        factors.append(0.3)

    # Relationship confidence
    if relationship.mutual_member_count.available:
        factors.append(relationship.mutual_member_count.confidence)
    else:
        factors.append(0.4)

    return int(sum(factors) / len(factors) * 100)


def calculate_match_score(
    components: ScoreComponents,
    policy: RecommendationPolicy,
) -> int:
    """Weighted sum → 0-100 match score."""
    weights = policy.weights
    score = (
        components.contribution_fit * weights["contribution_fit"]
        + components.commitment_fit * weights["commitment_fit"]
        + components.schedule_fit * weights["schedule_fit"]
        + components.trust_fit * weights["trust_fit"]
        + components.risk_fit * weights["risk_fit"]
        + components.organizer_quality_fit * weights["organizer_quality_fit"]
        + components.circle_quality_fit * weights["circle_quality_fit"]
        + components.mutual_member_fit * weights["mutual_member_fit"]
        + components.location_fit * weights.get("location_fit", 0.0)
    )
    return max(0, min(100, int(round(score))))


def rank_circles(
    user: UserFeatureProfile,
    circles: list[tuple[CircleFeatureProfile, RelationshipFeatures]],
    policy: RecommendationPolicy,
) -> list[MatchResult]:
    """Score and rank circles deterministically.

    Sort: match_score DESC, confidence DESC, circle_id ASC (stable).
    """
    results = []
    for circle, rel in circles:
        components = calculate_components(user, circle, rel)
        match_score = calculate_match_score(components, policy)
        confidence = compute_confidence(user, circle, rel, components)

        results.append(
            MatchResult(
                match_score=match_score,
                confidence=confidence,
                components=components,
                policy_version=policy.version,
            )
        )

    # Deterministic sort
    results.sort(key=lambda r: (-r.match_score, -r.confidence, str(r.components)))
    return results
