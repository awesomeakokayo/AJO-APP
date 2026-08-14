"""
Generic, in-process event bus with versioned, metadata-enriched domain events.

The bus itself stays generic: it dispatches DomainEvent envelopes to any
number of subscribers. Domain event *definitions* live in app.trust.events;
other modules (circles, wallet, notifications) define their own event names
but reuse this bus and the DomainEvent envelope.

Versioning: event types carry a ".v1" suffix (e.g. "identity.phone_verified.v1").
When a producer changes the payload shape it bumps the version (".v2");
subscribers can branch on it. Historical payloads are preserved by the outbox,
so old envelopes remain valid.

Delivery guarantees are provided by the outbox pattern (app.trust.outbox):
events are persisted transactionally with the state change, then a worker
drains them and calls `publish` here in the same process that holds the
subscribers.
"""

import dataclasses
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine

EventCallback = Callable[["DomainEvent"], Coroutine[Any, Any, None]]


@dataclass(frozen=True)
class DomainEvent:
    """Versioned envelope carried by the event bus.

    `type` always includes the version suffix, e.g. "identity.phone_verified.v1".
    """

    type: str
    actor: str
    source: str
    reason: str | None = None
    metadata: dict[str, Any] | None = None
    payload: dict[str, Any] | None = None
    user_id: str | None = None
    correlation_id: str | None = None
    event_id: str = dataclasses.field(default_factory=lambda: str(uuid.uuid4()))
    version: int = 1
    occurred_at: datetime = dataclasses.field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def base_type(self) -> str:
        return self.type.rsplit(".v", 1)[0] if ".v" in self.type else self.type

    @classmethod
    def build(
        cls,
        type: str,
        actor: str,
        source: str,
        reason: str | None = None,
        metadata: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
        user_id: str | None = None,
        correlation_id: str | None = None,
        version: int = 1,
    ) -> "DomainEvent":
        return cls(
            type=f"{type}.v{version}" if not type.endswith(f".v{version}") else type,
            actor=actor,
            source=source,
            reason=reason,
            metadata=metadata or {},
            payload=payload or {},
            user_id=user_id,
            correlation_id=correlation_id,
            version=version,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "type": self.type,
            "version": self.version,
            "occurred_at": self.occurred_at.isoformat(),
            "user_id": self.user_id,
            "correlation_id": self.correlation_id,
            "actor": self.actor,
            "source": self.source,
            "reason": self.reason,
            "metadata": self.metadata or {},
            "payload": self.payload or {},
        }


_subscribers: dict[str, list[EventCallback]] = {}


def subscribe(event_type: str, callback: EventCallback) -> None:
    """Register a callback for a full event type string
    (e.g. "identity.phone_verified.v1")."""
    if event_type not in _subscribers:
        _subscribers[event_type] = []
    if callback not in _subscribers[event_type]:
        _subscribers[event_type].append(callback)


async def publish(event: DomainEvent) -> None:
    """Dispatch an event to subscribers.

    Every subscriber still runs even if another fails (failure isolation), but
    any failure is re-raised after the pass so the caller — the outbox drainer
    — can record it and retry delivery instead of silently dropping the event.
    Subscribers remain responsible for logging their own failures.
    """
    failures: list[Exception] = []
    for cb in _subscribers.get(event.type, []):
        try:
            await cb(event)
        except Exception as exc:  # noqa: BLE001 - isolation: run everyone
            failures.append(exc)
    if failures:
        raise failures[0]


def count_subscribers() -> int:
    return sum(len(cbs) for cbs in _subscribers.values())


def clear_subscribers() -> None:
    _subscribers.clear()


def is_initialized() -> bool:
    return count_subscribers() > 0
