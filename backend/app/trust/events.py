"""Trust event registry: which events move which trust axis by how much.

Every event type that influences trust is declared here once, mapping to the
weight constant in app.trust.weights and to the TrustProfile sub-score it
feeds. The engine and all publishers share this registry, so the mapping can
never drift between modules.

TrustEvent rows use the *signed* weight (direction column is kept for
backwards compatibility and derived from the sign).
"""

from dataclasses import dataclass
from decimal import Decimal

from app.trust.weights import trust_weights

# Categories a trust event can feed.
CATEGORY_IDENTITY = "identity_confidence"
CATEGORY_CONTRIBUTION = "contribution_reliability"
CATEGORY_FINANCIAL = "financial_stability"
CATEGORY_OVERALL = "overall_adjustment"  # penalties applied straight to the index
CATEGORY_SECURITY_ONLY = "security_only"  # never creates a TrustEvent row


@dataclass(frozen=True)
class TrustEventSpec:
    event_type: str  # e.g. "identity.phone_verified"
    category: str  # one of the CATEGORY_* constants
    weight: Decimal  # signed
    version: int = 1

    @property
    def full_type(self) -> str:
        return f"{self.event_type}.v{self.version}"


def _specs() -> dict[str, TrustEventSpec]:
    w = trust_weights
    return {
        "identity.phone_verified": TrustEventSpec(
            "identity.phone_verified", CATEGORY_IDENTITY, w.phone_verified
        ),
        "identity.email_verified": TrustEventSpec(
            "identity.email_verified", CATEGORY_IDENTITY, w.email_verified
        ),
        "identity.nin_verified": TrustEventSpec(
            "identity.nin_verified", CATEGORY_IDENTITY, w.nin_verified
        ),
        "identity.bvn_verified": TrustEventSpec(
            "identity.bvn_verified", CATEGORY_IDENTITY, w.bvn_verified
        ),
        "identity.bank_verified": TrustEventSpec(
            "identity.bank_verified", CATEGORY_FINANCIAL, w.bank_verified
        ),
        "identity.face_verified": TrustEventSpec(
            "identity.face_verified", CATEGORY_IDENTITY, w.face_verified
        ),
        "identity.document_verified": TrustEventSpec(
            "identity.document_verified", CATEGORY_IDENTITY, w.document_verified
        ),
        "security.pin_reset": TrustEventSpec("security.pin_reset", CATEGORY_OVERALL, w.pin_reset),
        "security.failed_login_threshold": TrustEventSpec(
            "security.failed_login_threshold", CATEGORY_OVERALL, w.failed_login_threshold
        ),
        "admin.user_suspended": TrustEventSpec(
            "admin.user_suspended", CATEGORY_OVERALL, w.suspended
        ),
        "admin.user_reinstated": TrustEventSpec(
            "admin.user_reinstated", CATEGORY_OVERALL, w.reinstated
        ),
        "admin.trust_override": TrustEventSpec(
            "admin.trust_override", CATEGORY_OVERALL, Decimal("0")
        ),  # signed delta set at publish time
        # Phase 5 contribution facts. The Contribution Engine emits facts only;
        # the Trust Engine decides the score from these reserved weights.
        "contribution.paid_early": TrustEventSpec(
            "contribution.paid_early", CATEGORY_CONTRIBUTION, w.early_contribution
        ),
        "contribution.paid_on_time": TrustEventSpec(
            "contribution.paid_on_time", CATEGORY_CONTRIBUTION, w.on_time_contribution
        ),
        "contribution.paid_late": TrustEventSpec(
            "contribution.paid_late", CATEGORY_CONTRIBUTION, w.late_contribution
        ),
        "contribution.missed": TrustEventSpec(
            "contribution.missed", CATEGORY_CONTRIBUTION, w.missed_contribution
        ),
        "contribution.recovered": TrustEventSpec(
            "contribution.recovered", CATEGORY_CONTRIBUTION, w.recovered_contribution
        ),
        "circle.completed": TrustEventSpec(
            "circle.completed", CATEGORY_CONTRIBUTION, w.completed_circle
        ),
        # Security-only events: no trust delta, SecurityEvent rows only.
        "security.new_device": TrustEventSpec(
            "security.new_device", CATEGORY_SECURITY_ONLY, w.new_device
        ),
        "security.pin_changed": TrustEventSpec(
            "security.pin_changed", CATEGORY_SECURITY_ONLY, w.pin_changed
        ),
    }


TRUST_EVENT_SPECS: dict[str, TrustEventSpec] = _specs()


def get_spec(event_type: str) -> TrustEventSpec | None:
    return TRUST_EVENT_SPECS.get(event_type)


def is_trust_affecting(event_type: str) -> bool:
    spec = get_spec(event_type)
    return bool(spec and spec.category != CATEGORY_SECURITY_ONLY)
