"""Canonical risk-domain constants: scopes, levels, policy, and expiry."""

from datetime import timedelta

# --- Assessment scopes -------------------------------------------------------
# A scope identifies WHICH dimension of risk an assessment measures.
SCOPE_ORGANIZER_QUALITY = "organizer_quality"
SCOPE_SECURITY = "security"
SCOPE_OVERALL = "overall"

SCOPES = (SCOPE_ORGANIZER_QUALITY, SCOPE_SECURITY, SCOPE_OVERALL)

# --- Risk levels (ordinal, higher == riskier) --------------------------------
RISK_LOW = "low"
RISK_MEDIUM = "medium"
RISK_HIGH = "high"
RISK_CRITICAL = "critical"

RISK_LEVELS = (RISK_LOW, RISK_MEDIUM, RISK_HIGH, RISK_CRITICAL)

# risk_score (0-1) thresholds mapping to a risk level. Higher score == riskier.
# Each tuple is (upper_bound_exclusive, level); anything >= the last bound is
# RISK_CRITICAL.
RISK_LEVEL_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (0.35, RISK_LOW),
    (0.65, RISK_MEDIUM),
    (0.85, RISK_HIGH),
)

# --- Policy ------------------------------------------------------------------
# Single source of truth for the active scoring policy version.
RISK_POLICY_VERSION = "POLICY-1"

# Assessed snapshots are considered fresh for this long before a refresh is
# wanted. The nightly Celery task re-assesses every relevant user.
ASSESSMENT_TTL = timedelta(hours=24)

# Maximum waived-penalty count that can contribute to the penalty component, so
# a single forgiving organizer never dominates the score downward.
WAIVED_PENALTY_CAP = 5

# Organizer-quality weights. Engine components sum to 1.0.
ORGANIZER_WEIGHTS = {
    "completion_rate": 0.45,
    "payout_stability": 0.20,
    "maturity": 0.20,
    "dispute": 0.15,
}

# Service-level blend: final quality = base_quality * (1 - ORGANIZER_TRUST_BLEND)
# + organizer_trust_normalized * ORGANIZER_TRUST_BLEND. The trust index is the
# existing Trust/Organizer signal and is folded in at the service layer, not
# inside the pure engine, so the engine stays deterministic from raw signals.
ORGANIZER_TRUST_BLEND = 0.25

# Security weights. Sum of weights == 1.0.
SECURITY_WEIGHTS = {
    "failed_login": 0.50,
    "pin_reset": 0.25,
    "new_device": 0.15,
    "suspension": 0.10,
}

# Blending of organizer-quality and security into the overall risk (0-1, riskier).
ORGANIZER_RISK_WEIGHT = 0.70
SECURITY_RISK_WEIGHT = 0.30

# Confidence saturates as an organizer accumulates this many obligation
# observations; below it, scores regress toward the neutral baseline.
CONFIDENCE_SAMPLE_CAP = 20
