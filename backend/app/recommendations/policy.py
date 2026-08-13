"""Recommendation Policy — centralized configuration for ranking.

Single source of truth for weights, thresholds, diversity controls, etc.
Do not hardcode these values across the engine (§30, §132).
"""

from dataclasses import dataclass
from typing import ClassVar

from app.recommendations.constants import DEFAULT_POLICY


@dataclass(frozen=True)
class RecommendationPolicy:
    """Immutable policy snapshot for a ranking run."""

    version: str
    weights: dict[str, float]
    max_results: int
    candidate_pool_size: int
    max_per_organizer: int
    freshness_minutes: int
    min_confidence_threshold: float
    diversity_enabled: bool

    # Required feature keys (all must be present in weights)
    REQUIRED_FEATURES: ClassVar[set[str]] = {
        "contribution_fit",
        "commitment_fit",
        "schedule_fit",
        "trust_fit",
        "risk_fit",
        "organizer_quality_fit",
        "circle_quality_fit",
        "mutual_member_fit",
    }

    def __post_init__(self) -> None:
        # Validate weights
        if set(self.weights.keys()) != self.REQUIRED_FEATURES:
            raise ValueError(f"weights must contain exactly: {self.REQUIRED_FEATURES}")
        total = sum(self.weights.values())
        if abs(total - 1.0) > 0.001:
            raise ValueError(f"weights must sum to 1.0, got {total}")

    @classmethod
    def from_db(cls, policy: "RecommendationPolicy") -> "RecommendationPolicy":
        """Construct from DB model."""
        return cls(
            version=policy.version,
            weights=policy.weights,
            max_results=policy.max_results,
            candidate_pool_size=policy.candidate_pool_size,
            max_per_organizer=policy.max_per_organizer,
            freshness_minutes=policy.freshness_minutes,
            min_confidence_threshold=policy.min_confidence_threshold,
            diversity_enabled=policy.diversity_enabled,
        )

    @classmethod
    def default(cls) -> "RecommendationPolicy":
        """Fallback default policy (used if DB has no active policy)."""
        return cls(
            version=DEFAULT_POLICY["version"],
            weights=DEFAULT_POLICY["weights"],
            max_results=DEFAULT_POLICY["max_results"],
            candidate_pool_size=DEFAULT_POLICY["candidate_pool_size"],
            max_per_organizer=DEFAULT_POLICY["max_per_organizer"],
            freshness_minutes=DEFAULT_POLICY["freshness_minutes"],
            min_confidence_threshold=DEFAULT_POLICY["min_confidence_threshold"],
            diversity_enabled=DEFAULT_POLICY["diversity_enabled"],
        )

    def get_weight(self, feature: str) -> float:
        """Get weight for a feature, defaulting to 0 if missing."""
        return self.weights.get(feature, 0.0)


# Global default instance for pure-function contexts (tests, scripts)
DEFAULT_POLICY_INSTANCE: RecommendationPolicy = RecommendationPolicy.default()
