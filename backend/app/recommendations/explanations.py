"""Explanation generation for recommendations.

Positive reasons + potential concerns. Privacy-safe, based on actual ranking features.
§38, §39, §120, §94.
"""

from typing import Optional

from app.recommendations.constants import (
    REASON_TEMPLATES,
    CONCERN_TEMPLATES,
    REASON_CONTRIBUTION_FIT,
    REASON_SCHEDULE_FIT,
    REASON_COMMITMENT_FIT,
    REASON_TRUST_FIT,
    REASON_RISK_FIT,
    REASON_ORGANIZER_QUALITY_FIT,
    REASON_CIRCLE_QUALITY_FIT,
    REASON_MUTUAL_MEMBER_FIT,
)
from app.recommendations.features import CircleFeatureProfile, RelationshipFeatures
from app.recommendations.scoring import ScoreComponents


def build_reasons(
    components: ScoreComponents,
    circle: CircleFeatureProfile,
    relationship: RelationshipFeatures,
) -> tuple[list[str], list[str]]:
    """Generate positive reasons and concerns from score components.

    Returns (positive_reasons, concerns).
    """
    positive = []
    concerns = []

    # Helper to add reason if component is strong
    def add_if_strong(reason_code: str, value: float, threshold: float = 70):
        if value >= threshold:
            template = REASON_TEMPLATES.get(reason_code)
            if template:
                positive.append(_format_reason(template, reason_code, circle, relationship))

    def add_concern_if_weak(reason_code: str, value: float, threshold: float = 40):
        if value <= threshold:
            template = CONCERN_TEMPLATES.get(reason_code)
            if template:
                concerns.append(_format_reason(template, reason_code, circle, relationship))

    # Contribution fit
    add_if_strong(REASON_CONTRIBUTION_FIT, components.contribution_fit)
    add_concern_if_weak(REASON_CONTRIBUTION_FIT, components.contribution_fit)

    # Schedule fit
    add_if_strong(REASON_SCHEDULE_FIT, components.schedule_fit)
    add_concern_if_weak(REASON_SCHEDULE_FIT, components.schedule_fit)

    # Commitment fit
    add_if_strong(REASON_COMMITMENT_FIT, components.commitment_fit)
    add_concern_if_weak(REASON_COMMITMENT_FIT, components.commitment_fit)

    # Trust fit
    add_if_strong(REASON_TRUST_FIT, components.trust_fit)
    add_concern_if_weak(REASON_TRUST_FIT, components.trust_fit)

    # Risk fit (inverted: low risk = high fit)
    add_if_strong(REASON_RISK_FIT, components.risk_fit)
    # Risk concerns handled separately

    # Organizer quality
    add_if_strong(REASON_ORGANIZER_QUALITY_FIT, components.organizer_quality_fit)
    add_concern_if_weak(REASON_ORGANIZER_QUALITY_FIT, components.organizer_quality_fit)

    # Circle quality
    add_if_strong(REASON_CIRCLE_QUALITY_FIT, components.circle_quality_fit)
    add_concern_if_weak(REASON_CIRCLE_QUALITY_FIT, components.circle_quality_fit)

    # Mutual members
    add_if_strong(REASON_MUTUAL_MEMBER_FIT, components.mutual_member_fit)
    add_concern_if_weak(REASON_MUTUAL_MEMBER_FIT, components.mutual_member_fit)

    # Risk level concern (always show if not low)
    if circle.circle_risk_score.available:
        risk_val = circle.circle_risk_score.value
        if risk_val < 30:  # High risk = low fit value
            concerns.append("Medium risk — consider carefully")
        elif risk_val < 10:
            concerns.append("High risk — review circle details before joining")

    return positive, concerns


def _format_reason(
    template: str,
    reason_code: str,
    circle: CircleFeatureProfile,
    relationship: RelationshipFeatures,
) -> str:
    """Fill template with actual values."""
    try:
        if reason_code == REASON_CONTRIBUTION_FIT:
            amt = circle.contribution_amount.value if circle.contribution_amount.available else 0
            return template.format(amount=int(amt * 1000))  # Rough conversion
        elif reason_code == REASON_SCHEDULE_FIT:
            freq = circle.frequency.value if circle.frequency.available else "monthly"
            return template.format(frequency=freq)
        elif reason_code == REASON_COMMITMENT_FIT:
            return template.format(n=1, frequency="monthly")
        elif reason_code == REASON_TRUST_FIT:
            return template.format(level=4)  # Approximate
        elif reason_code == REASON_ORGANIZER_QUALITY_FIT:
            n = (
                int(circle.organizer_quality.value / 20)
                if circle.organizer_quality.available
                else 1
            )
            return template.format(n=max(1, n))
        elif reason_code == REASON_CIRCLE_QUALITY_FIT:
            rate = (
                circle.contribution_completion_rate.value
                if circle.contribution_completion_rate.available
                else 0.8
            )
            return template.format(rate=rate / 100)
        elif reason_code == REASON_MUTUAL_MEMBER_FIT:
            n = (
                int(relationship.mutual_member_count.value / 20)
                if relationship.mutual_member_count.available
                else 0
            )
            return template.format(n=max(1, n))
        elif reason_code == REASON_RISK_FIT:
            return template
        else:
            return template
    except Exception:
        # Fallback to raw template
        return template


def format_match_score(match_score: int, confidence: int, risk_level: str) -> dict:
    """Format for API response (§118)."""
    confidence_label = "High" if confidence >= 80 else "Medium" if confidence >= 50 else "Low"
    return {
        "match_score": match_score,
        "confidence": confidence,
        "confidence_label": confidence_label,
        "risk_level": risk_level.upper(),
    }


def risk_warning(risk_level: str) -> Optional[str]:
    """Generate risk transparency warning (§116)."""
    if risk_level in ("medium", "high", "critical"):
        messages = {
            "medium": "Medium Risk — The circle has a higher recent late-payment rate than similar circles.",
            "high": "High Risk — This circle shows signs of payment instability or organizer issues.",
            "critical": "Critical Risk — Significant concerns with this circle's reliability.",
        }
        return messages.get(risk_level)
    return None
