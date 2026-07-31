"""
Lightweight internal event bus.

Other modules (circles, wallet, notifications) can subscribe to auth events
by importing this module and registering callbacks. This avoids direct imports
of auth module internals.
"""

from typing import Any, Callable, Coroutine

EventCallback = Callable[..., Coroutine[Any, Any, None]]

_subscribers: dict[str, list[EventCallback]] = {}


def subscribe(event_type: str, callback: EventCallback) -> None:
    if event_type not in _subscribers:
        _subscribers[event_type] = []
    _subscribers[event_type].append(callback)


async def publish(event_type: str, **data: Any) -> None:
    callbacks = _subscribers.get(event_type, [])
    for cb in callbacks:
        await cb(**data)
