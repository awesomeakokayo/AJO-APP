"""Event subscriber wiring for the wallet.

The wallet is a pure producer: it publishes lifecycle and movement events
through the outbox and reacts to none of them. No business logic may live in
this module — the only registered callbacks are observability hooks (logging)
so developers can see wallet events flow in development.

Other modules (trust, notifications) subscribe themselves on the versioned
types in app.wallet.events when they care.
"""

from app.core.logging_ import get_logger
from app.shared.events import DomainEvent, subscribe
from app.wallet.events import ALL_WALLET_EVENTS, event_type_with_version

logger = get_logger(__name__)


async def _log_only(event: DomainEvent) -> None:
    """Observability hook: never mutates state."""
    logger.info(
        "Wallet event observed: %s (user=%s correlation=%s)",
        event.type,
        event.user_id,
        event.correlation_id,
    )


def register_wallet_subscribers() -> int:
    """Subscribe the observability hook to every wallet event type.

    Returns the number of subscriptions registered (used in startup logging).
    """
    for base_type in ALL_WALLET_EVENTS:
        subscribe(event_type_with_version(base_type), _log_only)
    return len(ALL_WALLET_EVENTS)


# Kept in sync with app.wallet.events.ALL_WALLET_EVENTS; used by tests to
# assert registration covers the canonical set.
SUBSCRIBED_EVENT_TYPES: list[str] = [
    event_type_with_version(base_type) for base_type in ALL_WALLET_EVENTS
]
