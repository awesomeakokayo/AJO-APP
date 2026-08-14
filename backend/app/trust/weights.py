"""Single source of truth for trust weight constants.

All weights are Decimals so accumulated scores never suffer float drift.
Values here are tuned by product; the engine in app.trust.engine consumes
only these constants via the event registry in app.trust.events.
"""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class TrustWeights:
    # Identity verification weights (accumulate into identity_confidence).
    phone_verified: Decimal = Decimal("0.25")
    email_verified: Decimal = Decimal("0.25")
    nin_verified: Decimal = Decimal("1.00")
    bvn_verified: Decimal = Decimal("0.75")
    bank_verified: Decimal = Decimal("0.50")
    face_verified: Decimal = Decimal("1.00")
    document_verified: Decimal = Decimal("0.50")

    # Security / lifecycle events.
    new_device: Decimal = Decimal("0.00")  # SecurityEvent only, no trust delta
    pin_changed: Decimal = Decimal("0.00")  # SecurityEvent only, no trust delta
    pin_reset: Decimal = Decimal("-0.25")
    failed_login_threshold: Decimal = Decimal("-0.25")
    suspended: Decimal = Decimal("-2.00")
    reinstated: Decimal = Decimal("0.00")  # suspension penalty is permanent

    # Future behaviour weights (reserved; not yet applied by the engine).
    early_contribution: Decimal = Decimal("0.25")
    on_time_contribution: Decimal = Decimal("0.15")
    completed_circle: Decimal = Decimal("0.50")
    positive_recommendation: Decimal = Decimal("0.25")
    positive_organizer_review: Decimal = Decimal("0.25")
    late_contribution: Decimal = Decimal("-0.25")
    missed_contribution: Decimal = Decimal("-0.75")
    circle_abandonment: Decimal = Decimal("-1.00")
    valid_dispute: Decimal = Decimal("-1.00")

    # Phase 5 contribution-recovery credit: a missed obligation that is later
    # paid partially restores reputation. Modest by design; product-tunable.
    recovered_contribution: Decimal = Decimal("0.10")


trust_weights = TrustWeights()


# Sub-score categories that feed the overall index.
TRUST_CATEGORIES = (
    "identity_confidence",
    "contribution_reliability",
    "community_rating",
    "organizer_rating",
    "financial_stability",
)

# Cap for each 0-1 sub-score.
CATEGORY_CAP = Decimal("1.00")

# Overall index is on a 0-5 scale.
OVERALL_CAP = Decimal("5.00")

# Minimum overall index for each trust level.
LEVEL_THRESHOLDS = (
    (Decimal("0.5"), 1),
    (Decimal("1.5"), 2),
    (Decimal("2.5"), 3),
    (Decimal("3.5"), 4),
    (Decimal("4.5"), 5),
)
