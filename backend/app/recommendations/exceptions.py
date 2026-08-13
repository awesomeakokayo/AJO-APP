"""Recommendation Engine exceptions."""


class RecommendationError(Exception):
    """Base exception for recommendation errors."""

    pass


class RecommendationUnavailable(RecommendationError):
    """Recommendation engine is temporarily unavailable."""

    pass


class RecommendationPolicyNotFound(RecommendationError):
    """No active recommendation policy found."""

    pass


class RecommendationGenerationFailed(RecommendationError):
    """Failed to generate recommendations."""

    pass


class InvalidRecommendationContext(RecommendationError):
    """Invalid context for recommendation (e.g., user not eligible)."""

    pass


class RecommendationAccessDenied(RecommendationError):
    """User not authorized to access this recommendation."""

    pass


class InvalidFeedback(RecommendationError):
    """Invalid feedback type or parameters."""

    pass
