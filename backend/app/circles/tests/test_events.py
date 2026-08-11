"""Unit tests: event canonical types, subscriber wiring, audit/activity rows."""

from app.circles.events import (
    ALL_CIRCLE_EVENTS,
    EVENT_CIRCLE_COMPLETED,
    EVENT_CIRCLE_CREATED,
    EVENT_EXIT_APPROVED,
    EVENT_EXIT_REJECTED,
    EVENT_EXIT_REQUESTED,
    event_type_with_version,
    metadata_for_json,
)
from app.circles.subscriber import SUBSCRIBED_EVENT_TYPES, register_circle_subscribers
from app.shared.events import clear_subscribers, count_subscribers


def test_event_types_are_canonical_required_set():
    expected = {
        "circle.created",
        "invitation.generated",
        "join.requested",
        "join.approved",
        "join.rejected",
        "member.joined",
        "member.removed",
        "exit.requested",
        "exit.approved",
        "exit.rejected",
        "circle.activated",
        "circle.completed",
    }
    assert expected <= set(ALL_CIRCLE_EVENTS)


def test_event_type_with_version():
    assert event_type_with_version(EVENT_CIRCLE_CREATED) == "circle.created.v1"


def test_metadata_for_json():
    assert metadata_for_json({"a": 1}) == '{"a": 1}'
    assert metadata_for_json(None) is None


def test_subscriber_registration_covers_canonical_set():
    clear_subscribers()
    n = register_circle_subscribers()
    assert n == len(ALL_CIRCLE_EVENTS)
    assert count_subscribers() >= len(ALL_CIRCLE_EVENTS)
    assert EVENT_CIRCLE_CREATED + ".v1" in SUBSCRIBED_EVENT_TYPES
    assert EVENT_CIRCLE_COMPLETED + ".v1" in SUBSCRIBED_EVENT_TYPES
    clear_subscribers()


def test_exit_events_are_versioned_types():
    assert event_type_with_version(EVENT_EXIT_REQUESTED) == "exit.requested.v1"
    assert event_type_with_version(EVENT_EXIT_APPROVED) == "exit.approved.v1"
    assert event_type_with_version(EVENT_EXIT_REJECTED) == "exit.rejected.v1"
