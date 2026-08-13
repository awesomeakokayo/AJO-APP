"""Canonical recommendation-domain constants: events, reason codes, defaults."""

from datetime import timedelta

# --- Recommendation event types (versioned in publisher) ----------------------
EVENT_RECOMMENDATION_GENERATED = "recommendation.generated"
EVENT_RECOMMENDATION_SHOWN = "recommendation.shown"
EVENT_RECOMMENDATION_VIEWED = "recommendation.viewed"
EVENT_RECOMMENDATION_OPENED = "recommendation.opened"
EVENT_RECOMMENDATION_APPLIED = "recommendation.applied"
EVENT_RECOMMENDATION_JOINED = "recommendation.joined"
EVENT_RECOMMENDATION_DISMISSED = "recommendation.dismissed"
EVENT_RECOMMENDATION_HIDDEN = "recommendation.hidden"

VERSION_SUFFIX = ".v1"

ALL_RECOMMENDATION_EVENTS = (
    EVENT_RECOMMENDATION_GENERATED,
    EVENT_RECOMMENDATION_SHOWN,
    EVENT_RECOMMENDATION_VIEWED,
    EVENT_RECOMMENDATION_OPENED,
    EVENT_RECOMMENDATION_APPLIED,
    EVENT_RECOMMENDATION_JOINED,
    EVENT_RECOMMENDATION_DISMISSED,
    EVENT_RECOMMENDATION_HIDDEN,
)


def event_type_with_version(base_type: str) -> str:
    return f"{base_type}{VERSION_SUFFIX}"


# --- Feedback types (stored in recommendation_feedback) -----------------------
FEEDBACK_VIEWED = "viewed"
FEEDBACK_OPENED = "opened"
FEEDBACK_APPLIED = "applied"
FEEDBACK_JOINED = "joined"
FEEDBACK_DISMISSED = "dismissed"
FEEDBACK_HIDDEN = "hidden"

FEEDBACK_TYPES = (
    FEEDBACK_VIEWED,
    FEEDBACK_OPENED,
    FEEDBACK_APPLIED,
    FEEDBACK_JOINED,
    FEEDBACK_DISMISSED,
    FEEDBACK_HIDDEN,
)

# Optional dismissal reasons (UI may surface these)
DISMISSAL_REASONS = (
    "too_expensive",
    "wrong_schedule",
    "wrong_circle_type",
    "already_know_organizer",
    "not_interested",
    "too_far_away",
)


# --- Reason codes for explanations (machine-readable, stable) -----------------
REASON_CONTRIBUTION_FIT = "contribution_fit"
REASON_SCHEDULE_FIT = "schedule_fit"
REASON_COMMITMENT_FIT = "commitment_fit"
REASON_TRUST_FIT = "trust_fit"
REASON_RISK_FIT = "risk_fit"
REASON_ORGANIZER_QUALITY_FIT = "organizer_quality_fit"
REASON_CIRCLE_QUALITY_FIT = "circle_quality_fit"
REASON_MUTUAL_MEMBER_FIT = "mutual_member_fit"
REASON_LOCATION_FIT = "location_fit"

ALL_REASON_CODES = (
    REASON_CONTRIBUTION_FIT,
    REASON_SCHEDULE_FIT,
    REASON_COMMITMENT_FIT,
    REASON_TRUST_FIT,
    REASON_RISK_FIT,
    REASON_ORGANIZER_QUALITY_FIT,
    REASON_CIRCLE_QUALITY_FIT,
    REASON_MUTUAL_MEMBER_FIT,
    REASON_LOCATION_FIT,
)

# Human-readable templates (safe for user-facing display)
REASON_TEMPLATES = {
    REASON_CONTRIBUTION_FIT: "₦{amount:,.0f} contribution matches your recent history",
    REASON_SCHEDULE_FIT: "{frequency} schedule matches your participation pattern",
    REASON_COMMITMENT_FIT: "Low current commitment conflict",
    REASON_TRUST_FIT: "Your trust level ({level}/5) fits this circle's requirements",
    REASON_RISK_FIT: "Low-risk circle",
    REASON_ORGANIZER_QUALITY_FIT: "Organizer has completed {n} circles with strong reliability",
    REASON_CIRCLE_QUALITY_FIT: "Circle has {rate:.0%} on-time contribution rate",
    REASON_MUTUAL_MEMBER_FIT: "You share {n} trusted connection(s) with this circle",
    REASON_LOCATION_FIT: "Popular in your area",
}

# Concern templates (potential negatives)
CONCERN_TEMPLATES = {
    REASON_CONTRIBUTION_FIT: "This circle requires a higher contribution than your usual range",
    REASON_SCHEDULE_FIT: "Schedule differs from your typical participation",
    REASON_COMMITMENT_FIT: "You already have {n} active {frequency} circle(s)",
    REASON_TRUST_FIT: "Your trust level is below the circle's minimum",
    REASON_RISK_FIT: "Medium risk — consider carefully",
    REASON_ORGANIZER_QUALITY_FIT: "Organizer has limited completion history",
    REASON_CIRCLE_QUALITY_FIT: "Circle has higher late-payment rate than similar circles",
    REASON_MUTUAL_MEMBER_FIT: "No mutual connections with this circle",
}


# --- Time windows for recency (§14) ------------------------------------------
RECENCY_WINDOWS = {
    "recent_30d": timedelta(days=30),
    "recent_90d": timedelta(days=90),
    "recent_6m": timedelta(days=180),
    "lifetime": None,
}

# Centralized default policy values (§133)
DEFAULT_POLICY_VERSION = "recommendation_v1"

DEFAULT_WEIGHTS = {
    "contribution_fit": 0.25,
    "commitment_fit": 0.15,
    "schedule_fit": 0.10,
    "trust_fit": 0.15,
    "risk_fit": 0.15,
    "organizer_quality_fit": 0.10,
    "circle_quality_fit": 0.05,
    "mutual_member_fit": 0.05,
}

DEFAULT_POLICY = {
    "version": DEFAULT_POLICY_VERSION,
    "weights": DEFAULT_WEIGHTS,
    "max_results": 10,
    "candidate_pool_size": 500,
    "max_per_organizer": 2,
    "freshness_minutes": 30,
    "min_confidence_threshold": 0.3,
    "diversity_enabled": True,
}
