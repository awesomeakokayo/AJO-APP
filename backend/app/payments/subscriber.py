"""Payments event subscribers.

Payments is an event PRODUCER in Phase 4: it enqueues payment.* events through
the shared outbox but consumes nothing yet (circles will consume payment
events in Phase 5; ops tooling may consume reconciliation mismatches). This
module exists so main.py registration stays uniform; it currently registers no
listeners, which is the intended state.
"""

from app.core.logging_ import get_logger

logger = get_logger(__name__)


def register_payment_subscribers() -> None:
    logger.debug("Payments context: no inbound event subscriptions in Phase 4")
