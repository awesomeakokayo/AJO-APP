"""Organizer diversity: max_per_organizer caps circles from the same organizer."""

from uuid import uuid4

from app.recommendations.diversity import diversify
from app.recommendations.features import CircleFeatureProfile, FeatureValue
from app.recommendations.policy import RecommendationPolicy
from app.recommendations.scoring import MatchResult, ScoreComponents


def _circle(*, organizer_id=None):
    return CircleFeatureProfile(
        circle_id=uuid4(),
        organizer_id=organizer_id,
        contribution_amount=FeatureValue.available_value(60.0),
        frequency=FeatureValue.available_value(90.0),
    )


def _result():
    return MatchResult(
        match_score=90,
        confidence=90,
        components=ScoreComponents(
            contribution_fit=90.0,
            commitment_fit=90.0,
            schedule_fit=90.0,
            trust_fit=90.0,
            risk_fit=90.0,
            organizer_quality_fit=90.0,
            circle_quality_fit=90.0,
            mutual_member_fit=90.0,
            location_fit=50.0,
        ),
        policy_version="test",
    )


def _policy(*, max_results=10, max_per_organizer=2):
    base = RecommendationPolicy.default()
    return RecommendationPolicy(
        version=base.version,
        weights=base.weights,
        max_results=max_results,
        candidate_pool_size=base.candidate_pool_size,
        max_per_organizer=max_per_organizer,
        freshness_minutes=base.freshness_minutes,
        min_confidence_threshold=base.min_confidence_threshold,
        diversity_enabled=True,
    )


def _ranked(circles):
    return [(_result(), circle) for circle in circles]


class TestOrganizerDiversity:
    def test_same_organizer_capped_at_max_per_organizer(self):
        org = uuid4()
        circles = [_circle(organizer_id=org) for _ in range(6)]
        selected = diversify(_ranked(circles), _policy(max_per_organizer=2))

        assert len(selected) == 2

    def test_different_organizers_all_pass(self):
        circles = [_circle(organizer_id=uuid4()) for _ in range(6)]
        selected = diversify(_ranked(circles), _policy(max_per_organizer=1))

        assert len(selected) == 6

    def test_fallback_when_organizer_unknown_treats_as_unique(self):
        circles = [_circle(organizer_id=None) for _ in range(6)]
        selected = diversify(_ranked(circles), _policy(max_per_organizer=1))

        # Unknown organizer falls back to per-circle identity, so nothing capped
        assert len(selected) == 6

    def test_fill_relaxes_amount_and_frequency_but_keeps_organizer(self):
        org = uuid4()
        circles = [_circle(organizer_id=org) for _ in range(5)]
        # max_results above cap: skipped organizer-excess circles must not be
        # resurrected by the relaxed fill pass
        selected = diversify(_ranked(circles), _policy(max_results=5, max_per_organizer=2))

        assert len(selected) == 2