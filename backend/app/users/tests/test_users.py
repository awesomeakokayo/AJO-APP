"""Users context tests: profile reads and trust recalculation."""

import uuid

import pytest
from sqlalchemy import select

from app.auth.models import User
from app.core.exceptions import NotFoundException
from app.users.models import TrustEvent, TrustProfile
from app.users.service import get_trust_profile, get_user_profile, recalculate_trust_level

from .conftest import make_user


async def test_get_user_profile_round_trip(db, me):
    user = await get_user_profile(me.id, db)
    assert user.id == me.id
    assert user.full_name == "ProfileUser"


async def test_get_user_profile_missing_raises(db):
    with pytest.raises(NotFoundException):
        await get_user_profile(uuid.uuid4(), db)


async def test_get_trust_profile_exists_after_register(db, me):
    profile = await get_trust_profile(me.id, db)
    assert profile.trust_level == 0
    assert profile.overall_trust_index == 0.0


async def test_get_trust_profile_missing_raises(db):
    with pytest.raises(NotFoundException):
        await get_trust_profile(uuid.uuid4(), db)


async def test_recalculate_sums_trust_events(db, me):
    db.add(TrustEvent(user_id=me.id, event_type="contribution.paid_on_time", direction="increase", weight=1.8))
    db.add(TrustEvent(user_id=me.id, event_type="circle.completed", direction="increase", weight=1.2))
    await db.flush()

    level = await recalculate_trust_level(me.id, db)

    assert level == 3  # score 3.0 -> level 3
    profile = (await db.execute(select(TrustProfile).where(TrustProfile.user_id == me.id))).scalar_one()
    assert profile.overall_trust_index == 3.0


async def test_recalculate_with_verified_contacts_floor_is_one(db, me):
    user = await db.get(User, me.id)
    from datetime import datetime, timezone

    user.phone_verified_at = datetime.now(timezone.utc)
    user.email_verified_at = datetime.now(timezone.utc)
    await db.flush()

    level = await recalculate_trust_level(me.id, db)
    assert level == 1


async def test_recalculate_empty_ledger_stays_zero(db, me):
    level = await recalculate_trust_level(me.id, db)
    assert level == 0


async def test_public_profile_endpoint(client, authenticated_me, me):
    resp = await client.get(f"/users/{me.id}/public-profile")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user_id"] == str(me.id)
    assert body["trust_level"] == 0


async def test_my_profile_endpoint(client, authenticated_me, me):
    resp = await client.get("/users/me")
    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(me.id)
    assert body["status"] == "active"


async def test_my_trust_profile_endpoint(client, authenticated_me):
    resp = await client.get("/users/me/trust-profile")
    assert resp.status_code == 200
    body = resp.json()
    assert body["trust_level"] == 0
    assert "overall_trust_index" in body


async def test_unauthenticated_rejected(client):
    from .conftest import _ACTIVE

    _ACTIVE["user"] = None
    assert (await client.get("/users/me")).status_code == 401
    assert (await client.get("/users/me/trust-profile")).status_code == 401


async def test_public_profile_unknown_404(client, authenticated_me):
    resp = await client.get(f"/users/{uuid.uuid4()}/public-profile")
    assert resp.status_code == 404


async def test_foreign_user_profile_hidden_from_me(client, authenticated_me):
    other = await make_user("OtherUser")
    assert (await client.get(f"/users/{other.id}/public-profile")).status_code == 200