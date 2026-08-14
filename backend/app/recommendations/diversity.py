"""Diversification of recommendation results.

Prevents organizer/amount/frequency monopolization (§37, §38, §76).
Deterministic, policy-driven, never sacrifices eligibility/quality for variety.
"""

from dataclasses import dataclass

from app.recommendations.policy import RecommendationPolicy
from app.recommendations.scoring import MatchResult
from app.recommendations.features import CircleFeatureProfile


@dataclass
class DiversifiedResult:
    """Result after diversification with tracking."""

    match_result: MatchResult
    circle: CircleFeatureProfile
    selected: bool = False
    skip_reason: str = ""


def diversify(
    ranked: list[tuple[MatchResult, CircleFeatureProfile]],
    policy: RecommendationPolicy,
) -> list[tuple[MatchResult, CircleFeatureProfile]]:
    """Apply diversification to ranked results.

    Rules:
    - Max `max_per_organizer` circles from same organizer in top N
    - Spread across contribution amounts (max 3 in same bucket)
    - Spread across frequencies (max 4 in same frequency)
    - Deterministic: first-come (already ranked) gets priority
    """
    if not policy.diversity_enabled:
        return [r for r, _ in ranked]

    max_per_org = policy.max_per_organizer
    max_results = policy.max_results

    # Track counts
    org_counts: dict[str, int] = {}
    amount_buckets: dict[str, int] = {}
    freq_counts: dict[str, int] = {}

    # Amount buckets (rough)
    def amount_bucket(amt_value: float) -> str:
        if amt_value < 20:
            return "micro"
        if amt_value < 50:
            return "low"
        if amt_value < 80:
            return "medium"
        return "high"

    diversified = []
    skipped = []

    def organizer_key(circle: CircleFeatureProfile) -> str:
        # Real organizer id when available; fall back to circle_id only when
        # the profile was built without organizer context (never the case for
        # DB-sourced profiles, but keeps callers/decorators safe).
        return str(circle.organizer_id) if circle.organizer_id is not None else str(circle.circle_id)

    for match_result, circle in ranked:
        if len(diversified) >= max_results:
            skipped.append((match_result, circle, "max_results_reached"))
            continue

        # Organizer diversity
        org_id = organizer_key(circle)
        org_count = org_counts.get(org_id, 0)
        if org_count >= max_per_org:
            skipped.append((match_result, circle, f"organizer_limit_{max_per_org}"))
            continue

        # Amount diversity
        amt_bucket = amount_bucket(
            circle.contribution_amount.value if circle.contribution_amount.available else 50
        )
        if amount_buckets.get(amt_bucket, 0) >= 3:
            skipped.append((match_result, circle, "amount_bucket_limit"))
            continue

        # Frequency diversity
        freq = circle.frequency.value if circle.frequency.available else "unknown"
        if freq_counts.get(freq, 0) >= 4:
            skipped.append((match_result, circle, "frequency_limit"))
            continue

        # Accept this circle
        org_counts[org_id] = org_count + 1
        amount_buckets[amt_bucket] = amount_buckets.get(amt_bucket, 0) + 1
        freq_counts[freq] = freq_counts.get(freq, 0) + 1
        diversified.append((match_result, circle))

    # If we have fewer than max_results, fill from skipped (relaxed constraints)
    if len(diversified) < max_results:
        for match_result, circle, reason in skipped:
            if len(diversified) >= max_results:
                break
            # Relax: only enforce organizer limit
            org_id = organizer_key(circle)
            if org_counts.get(org_id, 0) < max_per_org:
                org_counts[org_id] = org_counts.get(org_id, 0) + 1
                diversified.append((match_result, circle))

    return diversified[:max_results]


def apply_deterministic_tiebreak(
    results: list[tuple[MatchResult, CircleFeatureProfile]],
) -> list[tuple[MatchResult, CircleFeatureProfile]]:
    """Stable sort for equal/near-equal scores (§69, §70).

    Uses: confidence DESC, quality proxy DESC, circle_id ASC.
    """

    def sort_key(item):
        match_result, circle = item
        quality = circle.organizer_quality.value if circle.organizer_quality.available else 50
        return (
            -match_result.match_score,
            -match_result.confidence,
            -quality,
            str(circle.circle_id),
        )

    return sorted(results, key=sort_key)
