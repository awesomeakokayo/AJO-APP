"""Unit tests for the pure trust scoring engine (no I/O)."""

from decimal import Decimal

from app.trust.engine import EventLedgerItem, compute_snapshot


def _ev(event_type, weight):
    return EventLedgerItem(event_type, Decimal(str(weight)))


def test_empty_ledger_is_zero():
    s = compute_snapshot([])
    assert s.overall_trust_index == 0.0
    assert s.trust_level == 0
    assert s.identity_confidence == 0.0


def test_phone_verification_moves_identity_axis():
    s = compute_snapshot([_ev("identity.phone_verified", 0.25)])
    assert s.identity_confidence == 0.25
    assert s.overall_trust_index == 0.25
    assert s.trust_level == 0


def test_nin_pushes_over_threshold_to_level_1():
    s = compute_snapshot([_ev("identity.nin_verified", 1.00)])
    assert s.overall_trust_index == 1.0
    assert s.trust_level == 1


def test_identity_subscore_caps_at_one():
    s = compute_snapshot(
        [
            _ev("identity.phone_verified", 0.25),
            _ev("identity.email_verified", 0.25),
            _ev("identity.nin_verified", 1.00),
            _ev("identity.bvn_verified", 0.75),
            _ev("identity.face_verified", 1.00),
        ]
    )
    assert s.identity_confidence == 1.0
    assert s.overall_trust_index == 1.0


def test_bank_verification_feeds_financial_axis():
    s = compute_snapshot([_ev("identity.bank_verified", 0.50)])
    assert s.financial_stability == 0.5
    assert s.overall_trust_index == 0.5
    assert s.trust_level == 1


def test_pin_reset_penalty_applies_to_overall():
    s = compute_snapshot(
        [
            _ev("identity.phone_verified", 0.25),
            _ev("identity.email_verified", 0.25),
            _ev("security.pin_reset", -0.25),
        ]
    )
    assert s.identity_confidence == 0.5
    assert s.overall_trust_index == 0.25


def test_suspension_is_harsh_penalty():
    s = compute_snapshot(
        [
            _ev("identity.nin_verified", 1.00),
            _ev("identity.bvn_verified", 0.75),
            _ev("admin.user_suspended", -2.00),
        ]
    )
    assert s.overall_trust_index == 0.0
    assert s.trust_level == 0


def test_reinstatement_does_not_undo_suspension():
    s = compute_snapshot(
        [
            _ev("identity.nin_verified", 1.00),
            _ev("admin.user_suspended", -2.00),
            _ev("admin.user_reinstated", 0.00),
        ]
    )
    assert s.overall_trust_index == 0.0


def test_unknown_event_types_are_ignored():
    s = compute_snapshot([_ev("wallet.deposit", 9.0), _ev("totally.unknown", -9.0)])
    assert s.overall_trust_index == 0.0


def test_overall_caps_at_five():
    s = compute_snapshot(
        [
            _ev("identity.phone_verified", 0.25),
            _ev("identity.email_verified", 0.25),
            _ev("identity.nin_verified", 1.00),
            _ev("identity.bvn_verified", 0.75),
            _ev("identity.face_verified", 1.00),
            _ev("identity.bank_verified", 0.50),
            _ev("admin.trust_override", 5.0),
        ]
    )
    assert s.overall_trust_index == 5.0
    assert s.trust_level == 5


def test_level_thresholds():
    cases = [
        (0.0, 0),
        (0.5, 1),
        (1.5, 2),
        (2.5, 3),
        (3.5, 4),
        (4.5, 5),
    ]
    for score, level in cases:
        s = compute_snapshot([_ev("admin.trust_override", score)])
        assert s.trust_level == level, f"score {score} -> {s.trust_level}"


def test_security_only_events_do_not_affect_score():
    s = compute_snapshot(
        [
            _ev("security.new_device", 0.00),
            _ev("security.pin_changed", 0.00),
        ]
    )
    assert s.overall_trust_index == 0.0
