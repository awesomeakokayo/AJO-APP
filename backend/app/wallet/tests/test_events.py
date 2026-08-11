"""Event publishing: outbox enqueue in the producer's transaction, versioning,
subscriber registration."""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.trust.models import OutboxEvent
from app.wallet import events as wallet_events
from app.wallet.events import (
    ALL_WALLET_EVENTS,
    VERSION_SUFFIX,
    event_type_with_version,
    metadata_for_json,
    publish_wallet_event,
)
from app.wallet.subscriber import (
    SUBSCRIBED_EVENT_TYPES,
    register_wallet_subscribers,
)


async def test_publish_enqueues_versioned_event(session: AsyncSession):
    event = await publish_wallet_event(
        session,
        wallet_events.EVENT_WALLET_CREDITED,
        user_id=None,
        correlation_id="corr-1",
        payload={"amount_kobo": 500},
    )
    assert event.type == f"{wallet_events.EVENT_WALLET_CREDITED}.v1"
    rows = (await session.execute(select(OutboxEvent))).scalars().all()
    assert any(row.event_type == f"{wallet_events.EVENT_WALLET_CREDITED}.v1" for row in rows)


async def test_publish_event_metadata_shape(session: AsyncSession):
    event = await publish_wallet_event(
        session,
        wallet_events.EVENT_FUNDS_HELD,
        user_id=None,
        metadata={"hold_id": "abc"},
        payload={"amount_kobo": 100},
    )
    blob = event.to_dict()
    assert blob["source"] == "wallet"
    assert blob["payload"]["amount_kobo"] == 100
    assert blob["metadata"] == {"hold_id": "abc"}


async def test_version_suffix_contract():
    for base_type in ALL_WALLET_EVENTS:
        assert event_type_with_version(base_type).endswith(VERSION_SUFFIX)
        assert base_type not in SUBSCRIBED_EVENT_TYPES  # subscribers use versioned types


async def test_subscriber_registration_coverage():
    before = SUBSCRIBED_EVENT_TYPES
    count = register_wallet_subscribers()
    assert count == len(ALL_WALLET_EVENTS)
    assert len(before) == len(ALL_WALLET_EVENTS)
    assert set(before) == {event_type_with_version(t) for t in ALL_WALLET_EVENTS}


async def test_metadata_for_json():
    assert metadata_for_json(None) is None
    assert json.loads(metadata_for_json({"a": 1})) == {"a": 1}
    assert json.loads(metadata_for_json({})) == {}
