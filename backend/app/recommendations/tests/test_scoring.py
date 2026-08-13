"""Unit tests for scoring components (pure functions)."""

from app.recommendations.features import FeatureValue
from app.recommendations.scoring import (
    ScoreComponents,
    calculate_components,
    calculate_match_score,
    compute_confidence,
    normalize_commitment_fit,
    normalize_contribution_fit,
    normalize_circle_quality_fit,
    normalize_location_fit,
    normalize_mutual_member_fit,
    normalize_organizer_quality_fit,
    normalize_risk_fit,
    normalize_schedule_fit,
    normalize_trust_fit,
    rank_circles,
)
from app.recommendations.policy import RecommendationPolicy


def make_user_features(**overrides):
    defaults = {
        "trust_index": FeatureValue.available_value(80.0),
        "trust_level": FeatureValue.available_value(80.0),
        "trust_confidence": FeatureValue.available_value(80.0),
        "completed_circles": FeatureValue.available_value(50.0),
        "active_circles": FeatureValue.available_value(30.0),
        "contribution_completion_rate": FeatureValue.available_value(95.0),
        "on_time_rate": FeatureValue.available_value(90.0),
        "late_rate": FeatureValue.available_value(5.0),
        "missed_rate": FeatureValue.available_value(5.0),
        "avg_contribution_amount": FeatureValue.available_value(60.0),
        "contribution_amount_min": FeatureValue.available_value(40.0),
        "contribution_amount_max": FeatureValue.available_value(80.0),
        "preferred_frequency": FeatureValue.available_value(90.0),
        "current_commitment_total": FeatureValue.available_value(40.0),
        "current_commitment_count": FeatureValue.available_value(25.0),
        "risk_score": FeatureValue.available_value(85.0),
        "risk_level": FeatureValue.available_value(90.0),
        "risk_confidence": FeatureValue.available_value(80.0),
        "phone_verified": True,
        "email_verified": True,
    }
    defaults.update(overrides)
    from app.recommendations.features import UserFeatureProfile

    return UserFeatureProfile(user_id="test-user", **defaults)


def make_circle_features(**overrides):
    defaults = {
        "circle_trust_score": FeatureValue.available_value(75.0),
        "circle_risk_score": FeatureValue.available_value(85.0),
        "organizer_quality": FeatureValue.available_value(80.0),
        "organizer_quality_confidence": FeatureValue.available_value(90.0),
        "member_count": FeatureValue.available_value(50.0),
        "available_slots": FeatureValue.available_value(70.0),
        "contribution_amount": FeatureValue.available_value(60.0),
        "frequency": FeatureValue.available_value(90.0),
        "cycle_count": FeatureValue.available_value(60.0),
        "completed_cycles": FeatureValue.available_value(70.0),
        "contribution_completion_rate": FeatureValue.available_value(90.0),
        "late_rate": FeatureValue.available_value(10.0),
        "missed_rate": FeatureValue.available_value(5.0),
        "dispute_rate": FeatureValue.unavailable("no_data"),
        "payout_success_rate": FeatureValue.available_value(95.0),
        "circle_age_days": FeatureValue.available_value(50.0),
        "mutual_member_count": FeatureValue.unavailable("no_overlap"),
    }
    defaults.update(overrides)
    from app.recommendations.features import CircleFeatureProfile

    return CircleFeatureProfile(circle_id="test-circle", **defaults)


def make_relationship_features(**overrides):
    defaults = {
        "mutual_member_count": FeatureValue.unavailable("no_overlap"),
        "mutual_trust_avg": FeatureValue.unavailable("no_mutuals"),
        "organizer_prior_circles": FeatureValue.unavailable("no_prior"),
    }
    defaults.update(overrides)
    from app.recommendations.features import RelationshipFeatures

    return RelationshipFeatures(user_id="test-user", circle_id="test-circle", **defaults)


class TestNormalization:
    """Test individual feature normalizers."""

    def test_contribution_fit_exact_match(self):
        user = make_user_features(avg_contribution_amount=FeatureValue.available_value(60.0))
        circle = make_circle_features(contribution_amount=FeatureValue.available_value(60.0))
        score = normalize_contribution_fit(user, circle)
        assert score == 100.0

    def test_contribution_fit_mismatch(self):
        user = make_user_features(avg_contribution_amount=FeatureValue.available_value(30.0))
        circle = make_circle_features(contribution_amount=FeatureValue.available_value(90.0))
        score = normalize_contribution_fit(user, circle)
        assert 0 < score < 50

    def test_contribution_fit_missing_data(self):
        user = make_user_features(avg_contribution_amount=FeatureValue.unavailable("no_history"))
        circle = make_circle_features(contribution_amount=FeatureValue.available_value(60.0))
        score = normalize_contribution_fit(user, circle)
        assert score == 50.0

    def test_commitment_fit_no_commitments(self):
        user = make_user_features(
            current_commitment_total=FeatureValue.unavailable("no_commitments")
        )
        circle = make_circle_features(contribution_amount=FeatureValue.available_value(60.0))
        score = normalize_commitment_fit(user, circle)
        assert score == 75.0

    def test_commitment_fit_overloaded(self):
        user = make_user_features(current_commitment_total=FeatureValue.available_value(90.0))
        circle = make_circle_features(contribution_amount=FeatureValue.available_value(60.0))
        score = normalize_commitment_fit(user, circle)
        assert score < 50

    def test_schedule_fit(self):
        user = make_user_features(preferred_frequency=FeatureValue.available_value(90.0))
        circle = make_circle_features(frequency=FeatureValue.available_value(90.0))
        score = normalize_schedule_fit(user, circle)
        assert score == 90.0

    def test_trust_fit(self):
        user = make_user_features(trust_index=FeatureValue.available_value(100.0))
        circle = make_circle_features(circle_trust_score=FeatureValue.available_value(80.0))
        score = normalize_trust_fit(user, circle)
        assert 50 <= score <= 100

    def test_risk_fit(self):
        user = make_user_features(risk_score=FeatureValue.available_value(90.0))
        circle = make_circle_features(circle_risk_score=FeatureValue.available_value(85.0))
        score = normalize_risk_fit(user, circle)
        assert score > 80

    def test_organizer_quality_fit(self):
        circle = make_circle_features(
            organizer_quality=FeatureValue.available_value(80.0),
            organizer_quality_confidence=FeatureValue.available_value(90.0),
        )
        user = make_user_features()
        score = normalize_organizer_quality_fit(user, circle)
        assert 70 < score < 90

    def test_circle_quality_fit(self):
        circle = make_circle_features(
            contribution_completion_rate=FeatureValue.available_value(90.0),
            payout_success_rate=FeatureValue.available_value(95.0),
            late_rate=FeatureValue.available_value(10.0),
        )
        user = make_user_features()
        score = normalize_circle_quality_fit(user, circle)
        assert score > 80

    def test_mutual_member_fit_no_overlap(self):
        user = make_user_features()
        circle = make_circle_features()
        rel = make_relationship_features()
        score = normalize_mutual_member_fit(user, circle, rel)
        assert score == 50.0

    def test_location_fit_always_neutral(self):
        user = make_user_features()
        circle = make_circle_features()
        score = normalize_location_fit(user, circle)
        assert score == 50.0


class TestScoring:
    """Test full scoring pipeline."""

    def test_calculate_components(self):
        user = make_user_features()
        circle = make_circle_features()
        rel = make_relationship_features()

        components = calculate_components(user, circle, rel)

        assert isinstance(components, ScoreComponents)
        assert all(0 <= getattr(components, f) <= 100 for f in components.to_dict())

    def test_calculate_match_score(self):
        components = ScoreComponents(
            contribution_fit=90.0,
            commitment_fit=80.0,
            schedule_fit=90.0,
            trust_fit=85.0,
            risk_fit=90.0,
            organizer_quality_fit=80.0,
            circle_quality_fit=85.0,
            mutual_member_fit=60.0,
            location_fit=50.0,
        )
        policy = RecommendationPolicy.default()
        score = calculate_match_score(components, policy)
        assert 0 <= score <= 100

    def test_compute_confidence(self):
        user = make_user_features()
        circle = make_circle_features()
        rel = make_relationship_features()
        components = calculate_components(user, circle, rel)

        confidence = compute_confidence(user, circle, rel, components)
        assert 0 <= confidence <= 100

    def test_deterministic_ranking(self):
        """Same inputs → same ranking (§70)."""
        user = make_user_features()
        circle1 = make_circle_features(contribution_amount=FeatureValue.available_value(60.0))
        circle2 = make_circle_features(contribution_amount=FeatureValue.available_value(60.0))
        rel = make_relationship_features()

        policy = RecommendationPolicy.default()

        ranked1 = rank_circles(user, [(circle1, rel), (circle2, rel)], policy)
        ranked2 = rank_circles(user, [(circle1, rel), (circle2, rel)], policy)

        assert len(ranked1) == len(ranked2)
        for r1, r2 in zip(ranked1, ranked2):
            assert r1.match_score == r2.match_score
            assert r1.confidence == r2.confidence
