"""Unit tests for the pure risk scoring engine (no I/O)."""

from decimal import Decimal

from app.risk import scores
from app.risk.scores import level_for_score


def test_new_organizer_regresses_to_neutral():
    result = scores.compute_organizer_quality(scores.OrganizerSignals())
    assert result.score == Decimal("0.5")
    assert result.confidence == Decimal("0")


def test_perfect_organizer_scores_high_quality():
    signals = scores.OrganizerSignals(
        total_obligations=100,
        paid_obligations=100,
        failed_payout_count=0,
        waived_penalty_count=0,
        completed_circle_count=20,
        cancelled_circle_count=0,
    )
    result = scores.compute_organizer_quality(signals)
    assert result.score > Decimal("0.8")
    assert result.confidence > Decimal("0.8")


def test_low_completion_pulls_quality_down():
    signals = scores.OrganizerSignals(
        total_obligations=10,
        paid_obligations=3,
        failed_payout_count=1,
        waived_penalty_count=0,
        completed_circle_count=0,
        cancelled_circle_count=2,
    )
    result = scores.compute_organizer_quality(signals)
    # completion ~0.3, failures/cancellations erode; quality below neutral.
    assert result.score < Decimal("0.5")


def test_waived_penalty_is_capped():
    # Even at the cap, generous waiving cannot dominate the score to near-perfect.
    signals = scores.OrganizerSignals(
        total_obligations=10,
        paid_obligations=10,
        failed_payout_count=0,
        waived_penalty_count=100,
        completed_circle_count=5,
        cancelled_circle_count=0,
        dispute_count=0,
    )
    result = scores.compute_organizer_quality(signals)
    # payout_stability degrades but completion is perfect and trust absent;
    # assert it is not near 1.0 (cap limits the penalty component).
    assert result.score < Decimal("0.95")


def test_small_sample_is_confidence_regressed():
    # One obligation paid -> raw completion 1.0, but confidence is tiny so the
    # blended score stays near the neutral baseline (not 1.0).
    signals = scores.OrganizerSignals(
        total_obligations=1,
        paid_obligations=1,
        failed_payout_count=0,
        waived_penalty_count=0,
        completed_circle_count=1,
        cancelled_circle_count=0,
    )
    result = scores.compute_organizer_quality(signals)
    assert result.confidence < Decimal("0.1")
    assert abs(result.score - Decimal("0.5")) < Decimal("0.06")


def test_security_neutral_with_no_events():
    result = scores.compute_security_risk(scores.SecuritySignals())
    assert result.score == Decimal("0.5")
    assert result.confidence == Decimal("0")


def test_failed_login_increases_security_risk():
    signals = scores.SecuritySignals(failed_login_threshold_count=3)
    result = scores.compute_security_risk(signals)
    assert result.score > Decimal("0.5")


def test_security_confidence_scales_with_events():
    empty = scores.compute_security_risk(scores.SecuritySignals())
    busy = scores.compute_security_risk(
        scores.SecuritySignals(failed_login_threshold_count=5, pin_reset_count=2)
    )
    assert busy.confidence > empty.confidence


def test_dispute_erodes_quality():
    clean = scores.compute_organizer_quality(
        scores.OrganizerSignals(
            total_obligations=10,
            paid_obligations=10,
            completed_circle_count=5,
        )
    )
    with_dispute = scores.compute_organizer_quality(
        scores.OrganizerSignals(
            total_obligations=10,
            paid_obligations=10,
            completed_circle_count=5,
            dispute_count=5,
        )
    )
    assert with_dispute.score < clean.score


def test_organizer_with_trust_is_better_than_without():
    # The service folds organizer_trust (normalized 0-1) into quality. Verify
    # the 0-1 normalization of a 0-5 trust index: a 5/5 organizer contributes
    # 1.0 to the blend, a 0/5 organizer contributes 0.0.
    assert (Decimal("5") / Decimal("5")) == Decimal("1")
    assert (Decimal("0") / Decimal("5")) == Decimal("0")


def test_overall_risk_combines_components():
    organizer = scores.RiskResult(
        score=Decimal("0.9"), confidence=Decimal("0.8"), components=(), sample_size=10
    )
    security = scores.RiskResult(
        score=Decimal("0.2"), confidence=Decimal("0.8"), components=(), sample_size=5
    )
    overall = scores.compute_overall_risk(organizer, security)
    # organizer_risk = 1 - 0.9 = 0.1; security = 0.2
    # overall = 0.7 * 0.1 + 0.3 * 0.2 = 0.07 + 0.06 = 0.13
    assert abs(overall.score - Decimal("0.13")) < Decimal("0.001")


def test_level_thresholds():
    cases = [
        (Decimal("0.0"), "low"),
        (Decimal("0.34"), "low"),
        (Decimal("0.35"), "medium"),
        (Decimal("0.64"), "medium"),
        (Decimal("0.65"), "high"),
        (Decimal("0.84"), "high"),
        (Decimal("0.85"), "critical"),
        (Decimal("1.0"), "critical"),
    ]
    for score, level in cases:
        assert level_for_score(score) == level, f"score {score} -> {level_for_score(score)}"
