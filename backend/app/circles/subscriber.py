"""Event subscriber wiring for circles.

Circles is a pure producer: it publishes lifecycle events through the outbox
and reacts to none of them. No business logic may live in this module — the
only registered callbacks are observability hooks (logging) so developers can
see circle events flow in development.

Other modules subscribe to circles events themselves when they care (trust,
notifications, wallet) by listening on the versioned types in
app.circles.events.
"""

from app.circles.events import ALL_CIRCLE_EVENTS, event_type_with_version
from app.core.logging_ import get_logger
from app.shared.events import DomainEvent, subscribe

logger = get_logger(__name__)


async def _log_only(event: DomainEvent) -> None:
    """Observability hook: never mutates state."""
    logger.info(
        "Circle event observed: %s (user=%s correlation=%s)",
        event.type,
        event.user_id,
        event.correlation_id,
    )


def register_circle_subscribers() -> int:
    """Subscribe the observability hook to every circle event type.

    Returns the number of subscriptions registered (used in startup logging).
    """
    for base_type in ALL_CIRCLE_EVENTS:
        subscribe(event_type_with_version(base_type), _log_only)
    return len(ALL_CIRCLE_EVENTS)


# Kept in sync with app.circles.events.ALL_CIRCLE_EVENTS; used by tests to
# assert registration covers the canonical set.
SUBSCRIBED_EVENT_TYPES: list[str] = [
    event_type_with_version(base_type) for base_type in ALL_CIRCLE_EVENTS
]
