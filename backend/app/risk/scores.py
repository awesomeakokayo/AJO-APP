"""Pure, deterministic risk scoring engine.

No I/O lives here: every public function takes plain dataclasses / Decimals and
returns a plain result, so scoring is unit-testable in isolation and can never
drift between the service and the tests. The engine is the single source of
truth for how signals map to a [0, 1] risk score and a confidence value.

Score convention: 0.0 == no risk, 0.5 == neutral baseline, 1.0 == maximum risk.
For organizer *quality* the internal sub-score is 0.0 (worst) -> 1.0 (best),
which is flipped to "risk" (1 - quality) where it feeds the overall score.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.risk.constants import (
    CONFIDENCE_SAMPLE_CAP,
    ORGANIZER_RISK_WEIGHT,
    ORGANIZER_WEIGHTS,
    RISK_CRITICAL,
    RISK_LEVEL_THRESHOLDS,
    SECURITY_RISK_WEIGHT,
    SECURITY_WEIGHTS,
    WAIVED_PENALTY_CAP,
)

# A neutral quality/risk baseline. New or data-sparse users regress toward this
# so a small sample can never produce an extreme (poor) score automatically.
NEUTRAL = Decimal("0.5")


# --------------------------------------------------------------------------- #
# Signal containers
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class OrganizerSignals:
    """Raw, DB-derived signals describing an organizer's track record."""

    total_obligations: int = 0
    paid_obligations: int = 0
    failed_payout_count: int = 0
    waived_penalty_count: int = 0
    completed_circle_count: int = 0
    cancelled_circle_count: int = 0
    dispute_count: int = 0


@dataclass(frozen=True)
class SecuritySignals:
    """Raw, DB-derived signals describing a user's security posture."""

    failed_login_threshold_count: int = 0
    pin_reset_count: int = 0
    new_device_count: int = 0
    suspension_count: int = 0


@dataclass(frozen=True)
class ScoreComponent:
    name: str
    value: Decimal
    weight: Decimal


@dataclass(frozen=True)
class RiskResult:
    """Outcome of scoring one scope for one user."""

    score: Decimal
    confidence: Decimal
    components: tuple[ScoreComponent, ...]
    sample_size: int


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _clamp01(value: Decimal) -> Decimal:
    if value < Decimal("0"):
        return Decimal("0")
    if value > Decimal("1"):
        return Decimal("1")
    return value


def _confidence_for(sample_size: int, cap: int = CONFIDENCE_SAMPLE_CAP) -> Decimal:
    """Saturating confidence: 0 at 0 samples, ~0.63 at `cap`, approaching 1."""
    if sample_size <= 0:
        return Decimal("0")
    return _clamp01(Decimal(sample_size) / (Decimal(sample_size) + Decimal(cap)))


def level_for_score(score: Decimal) -> str:
    """Map a 0-1 overall risk score to a categorical level (higher == riskier)."""
    s = float(score)
    for threshold, level in RISK_LEVEL_THRESHOLDS:
        if s < threshold:
            return level
    return RISK_CRITICAL


# --------------------------------------------------------------------------- #
# Organizer quality
# --------------------------------------------------------------------------- #
def compute_organizer_quality(signals: OrganizerSignals) -> RiskResult:
    """Purely from raw signals, produce a 0-1 QUALITY score + confidence.

    The returned `score` is a quality metric (1.0 == excellent organizer). Down
    stream, overall risk flips this to (1 - quality).
    """
    w = ORGANIZER_WEIGHTS

    # Completion component: fraction of required obligations paid. New
    # organizers with no obligations regress to neutral.
    if signals.total_obligations > 0:
        completion_rate = Decimal(signals.paid_obligations) / Decimal(signals.total_obligations)
    else:
        completion_rate = NEUTRAL
    completion = completion_rate

    # Payout stability: each failure or capped waived penalty erodes stability.
    # waived penalties are capped so generosity can't dominate.
    failures = Decimal(signals.failed_payout_count)
    waived = Decimal(min(signals.waived_penalty_count, WAIVED_PENALTY_CAP))
    penalty_hits = failures + waived * Decimal("0.25")
    payout_stability = _clamp01(NEUTRAL + (NEUTRAL - penalty_hits * Decimal("0.1")))

    # Maturity: completed circles saturate at 10; cancellations erode it. When
    # there is no maturity signal at all, regress to neutral so a brand-new
    # organizer is never penalized below baseline for an empty track record.
    if signals.completed_circle_count == 0 and signals.cancelled_circle_count == 0:
        maturity = NEUTRAL
    else:
        maturity = _clamp01(
            Decimal(signals.completed_circle_count) / Decimal(10)
            - Decimal(signals.cancelled_circle_count) * Decimal("0.1")
        )

    # Disputes: where data exists, each dispute erodes quality directly.
    dispute_erode = Decimal(signals.dispute_count) * Decimal("0.15")
    dispute_component = _clamp01(NEUTRAL - dispute_erode)

    components = (
        ScoreComponent("completion_rate", _clamp01(completion), Decimal(w["completion_rate"])),
        ScoreComponent("payout_stability", payout_stability, Decimal(w["payout_stability"])),
        ScoreComponent("maturity", maturity, Decimal(w["maturity"])),
        ScoreComponent("dispute_component", dispute_component, Decimal(w["dispute"])),
    )

    quality = _clamp01(sum(c.value * c.weight for c in components))

    sample_size = signals.total_obligations + signals.completed_circle_count
    confidence = _confidence_for(sample_size)

    # Confidence-blend toward neutral so sparse organizers are never extreme.
    blended = confidence * quality + (Decimal(1) - confidence) * NEUTRAL

    return RiskResult(
        score=_clamp01(blended),
        confidence=confidence,
        components=components,
        sample_size=max(signals.total_obligations, signals.completed_circle_count),
    )


# --------------------------------------------------------------------------- #
# Security
# --------------------------------------------------------------------------- #
def compute_security_risk(signals: SecuritySignals) -> RiskResult:
    """Purely from raw signals, produce a 0-1 RISK score (1.0 == risky)."""
    w = SECURITY_WEIGHTS

    failed = Decimal(signals.failed_login_threshold_count)
    pin = Decimal(signals.pin_reset_count)
    device = Decimal(signals.new_device_count)
    susp = Decimal(signals.suspension_count)

    components = (
        ScoreComponent(
            "failed_login", _clamp01(failed * Decimal("0.20")), Decimal(w["failed_login"])
        ),
        ScoreComponent("pin_reset", _clamp01(pin * Decimal("0.10")), Decimal(w["pin_reset"])),
        ScoreComponent("new_device", _clamp01(device * Decimal("0.05")), Decimal(w["new_device"])),
        ScoreComponent("suspension", _clamp01(susp * Decimal("0.25")), Decimal(w["suspension"])),
    )

    risk = _clamp01(NEUTRAL + sum(c.value * c.weight for c in components))

    sample_size = (
        signals.failed_login_threshold_count
        + signals.pin_reset_count
        + signals.new_device_count
        + signals.suspension_count
    )
    confidence = _confidence_for(sample_size)
    blended = confidence * risk + (Decimal(1) - confidence) * NEUTRAL

    return RiskResult(
        score=_clamp01(blended),
        confidence=confidence,
        components=components,
        sample_size=sample_size,
    )


# --------------------------------------------------------------------------- #
# Overall
# --------------------------------------------------------------------------- #
def compute_overall_risk(organizer_quality: RiskResult, security_risk: RiskResult) -> RiskResult:
    """Combine organizer-quality and security into a single 0-1 risk score.

    organizer_quality.score is a QUALITY (1 == great); flip to risk. Users with
    no organizer history contribute the neutral baseline (0.5 risk).
    """
    organizer_risk = Decimal(1) - organizer_quality.score
    security = security_risk.score

    components = (
        ScoreComponent("organizer_risk", _clamp01(organizer_risk), Decimal(ORGANIZER_RISK_WEIGHT)),
        ScoreComponent("security_risk", _clamp01(security), Decimal(SECURITY_RISK_WEIGHT)),
    )
    overall = _clamp01(sum(c.value * c.weight for c in components))
    confidence = _clamp01((organizer_quality.confidence + security_risk.confidence) / Decimal(2))
    sample_size = organizer_quality.sample_size + security_risk.sample_size

    return RiskResult(
        score=_clamp01(overall),
        confidence=confidence,
        components=components,
        sample_size=sample_size,
    )
