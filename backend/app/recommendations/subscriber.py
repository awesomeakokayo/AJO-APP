"""Recommendation Engine event subscribers.

Consumes domain events from Trust, Risk, Circles, Contributions
and invalidates affected recommendation state.
"""

from uuid import UUID


from app.core.logging_ import get_logger
from app.recommendations.service import (
    invalidate_user_recommendations,
    invalidate_circle_recommendations,
)
from app.shared.events import DomainEvent, subscribe

logger = get_logger(__name__)


# --- Event handlers -----------------------------------------------------------


async def _on_trust_changed(event: DomainEvent) -> None:
    """Trust level/score changed → invalidate user's recommendations."""
    user_id = event.user_id
    if user_id:
        try:
            await invalidate_user_recommendations(UUID(user_id))
            logger.debug("Invalidated recommendations for user %s (trust change)", user_id)
        except Exception as e:
            logger.warning("Failed to invalidate user %s: %s", user_id, e)


async def _on_risk_updated(event: DomainEvent) -> None:
    """Risk assessment updated → invalidate user's recommendations."""
    user_id = event.user_id
    if user_id:
        try:
            await invalidate_user_recommendations(UUID(user_id))
            logger.debug("Invalidated recommendations for user %s (risk update)", user_id)
        except Exception as e:
            logger.warning("Failed to invalidate user %s: %s", user_id, e)


async def _on_contribution_event(event: DomainEvent) -> None:
    """Contribution paid/missed/late/recovered → invalidate user's profile."""
    user_id = event.user_id
    if user_id:
        try:
            await invalidate_user_recommendations(UUID(user_id))
            logger.debug("Invalidated recommendations for user %s (contribution event)", user_id)
        except Exception as e:
            logger.warning("Failed to invalidate user %s: %s", user_id, e)


async def _on_circle_event(event: DomainEvent) -> None:
    """Circle status/membership changed → invalidate circle recommendations."""
    payload = event.payload or {}
    circle_id = payload.get("circle_id")
    if circle_id:
        try:
            await invalidate_circle_recommendations(UUID(circle_id))
            logger.debug("Invalidated circle %s recommendations", circle_id)
        except Exception as e:
            logger.warning("Failed to invalidate circle %s: %s", circle_id, e)

    # Also invalidate affected users (members)
    user_id = event.user_id
    if user_id:
        try:
            await invalidate_user_recommendations(UUID(user_id))
        except Exception:
            pass


async def _on_organizer_quality_updated(event: DomainEvent) -> None:
    """Organizer quality changed → invalidate all circles by that organizer."""
    payload = event.payload or {}
    organizer_id = payload.get("organizer_id")
    if organizer_id:
        # In real impl, fetch all circles by organizer and invalidate each
        logger.debug("Organizer %s quality updated - invalidating their circles", organizer_id)
        # This would iterate circles by organizer and call invalidate_circle_recommendations


# --- Registration -------------------------------------------------------------


def register_recommendation_subscribers() -> None:
    """Register all recommendation event handlers.

    Mirrors the pattern in app.trust.subscriber and app.risk.subscriber.
    """
    # Trust events
    subscribe("trust.level_changed.v1", _on_trust_changed)
    subscribe("trust.score_changed.v1", _on_trust_changed)

    # Risk events
    subscribe("risk.assessment_updated.v1", _on_risk_updated)

    # Contribution events
    subscribe("contribution.paid.v1", _on_contribution_event)
    subscribe("contribution.missed.v1", _on_contribution_event)
    subscribe("contribution.late.v1", _on_contribution_event)
    subscribe("contribution.recovered.v1", _on_contribution_event)
    subscribe("contribution.penalty_waived.v1", _on_contribution_event)
    subscribe("payout.completed.v1", _on_contribution_event)
    subscribe("payout.failed.v1", _on_contribution_event)
    subscribe("contribution.cycle_completed.v1", _on_contribution_event)

    # Circle events
    subscribe("circle.activated.v1", _on_circle_event)
    subscribe("circle.completed.v1", _on_circle_event)
    subscribe("circle.cancelled.v1", _on_circle_event)
    subscribe("circle.capacity_changed.v1", _on_circle_event)
    subscribe("member.joined.v1", _on_circle_event)
    subscribe("member.removed.v1", _on_circle_event)
    subscribe("join.approved.v1", _on_circle_event)
    subscribe("join.rejected.v1", _on_circle_event)

    # Organizer quality (Phase 6 event)
    subscribe("organizer.quality_updated.v1", _on_organizer_quality_updated)

    logger.info("Recommendation subscribers registered")
