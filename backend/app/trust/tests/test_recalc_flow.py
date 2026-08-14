"""Integration tests: automatic trust recalculation through the outbox.

These exercise the real PostgreSQL + Redis stack: register -> verify ->
outbox drain -> subscriber recalc -> enriched TrustProfile / TrustEvent.
"""

import pytest
from sqlalchemy import select

from app.auth.service import confirm_pin_reset, register, request_pin_reset, verify_phone
from app.core.redis_client import get_redis
from app.db import base as db_base
from app.shared.events import clear_subscribers
from app.trust.outbox import drain_batch
from app.trust.models import OutboxEvent
from app.trust.subscriber import register_trust_subscribers
from app.users.models import TrustEvent, TrustProfile


@pytest.fixture(autouse=True)
async def _clean(clean_tables):
    register_trust_subscribers()
    yield
    clear_subscribers()


async def _register_user(session, phone, email):
    user = await register(
        full_name="Flow User",
        phone=phone,
        email=email,
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    await session.commit()
    return user


async def _get_otp(key):
    r = await get_redis()
    return await r.get(key)


def _profile_select(user_id):
    return select(TrustProfile).where(TrustProfile.user_id == user_id)


async def _drain(session) -> int:
    processed = await drain_batch(session)
    await session.commit()
    return processed


async def test_phone_verification_enqueues_and_recalculates():
    async with db_base.async_session_factory() as s:
        user = await _register_user(s, "+2348100000001", "flow1@example.com")

        otp = await _get_otp(f"otp:phone_verify:{user.id}")
        assert otp
        await verify_phone(user.id, otp, s)
        await s.commit()

        rows = (await s.execute(select(OutboxEvent))).scalars().all()
        assert len(rows) == 1
        assert rows[0].event_type == "identity.phone_verified.v1"
        assert rows[0].processed_at is None

        assert await _drain(s) == 1
        # The recalc triggered by that drain enqueues a trust.score_changed.v1
        # follow-up event (M4: trust changes now notify consumers); drain the
        # queue until stable.
        assert await _drain(s) == 1
        assert await _drain(s) == 0

        profile = (await s.execute(_profile_select(user.id))).scalar_one()
        assert profile.identity_confidence == 0.25
        assert profile.overall_trust_index == 0.25
        assert profile.trust_level == 0

        event = (await s.execute(select(TrustEvent))).scalars().one()
        assert event.previous_score == 0.0
        assert event.new_score == 0.25
        assert event.source == "phone_otp_verification"
        assert event.event_version == 1
        assert event.correlation_id == str(event.id)

        processed_rows = (await s.execute(select(OutboxEvent))).scalars().all()
        assert all(x.processed_at is not None for x in processed_rows)
        assert {r.event_type for r in processed_rows} >= {
            "identity.phone_verified.v1",
            "trust.score_changed.v1",
        }


async def test_pin_reset_applies_penalty_and_recalculates():
    async with db_base.async_session_factory() as s:
        user = await _register_user(s, "+2348100000002", "flow2@example.com")

        otp = await _get_otp(f"otp:phone_verify:{user.id}")
        await verify_phone(user.id, otp, s)
        await s.commit()
        await _drain(s)

        await request_pin_reset(user.phone, s)
        reset_otp = await _get_otp(f"pin_reset:{user.phone}")
        await confirm_pin_reset(user.phone, reset_otp, "9999", s)
        await s.commit()
        await _drain(s)
        await _drain(s)  # trust.score_changed follow-up from the pin-reset recalc (M4)

        profile = (await s.execute(_profile_select(user.id))).scalar_one()
        # 0.25 (phone) - 0.25 (pin reset) = 0.0
        assert profile.overall_trust_index == 0.0
        assert profile.trust_level == 0


async def test_admin_override_uses_compensating_event():
    from app.trust.service import apply_admin_override

    async with db_base.async_session_factory() as s:
        user = await _register_user(s, "+2348100000003", "flow3@example.com")

        await apply_admin_override(
            user_id=user.id,
            target_level=3,
            reason="manual review",
            admin_id=None,
            session=s,
        )
        await s.commit()
        await _drain(s)

        profile = (await s.execute(_profile_select(user.id))).scalar_one()
        assert profile.trust_level == 3
        assert profile.overall_trust_index == 2.5

        event = (
            (
                await s.execute(
                    select(TrustEvent).where(TrustEvent.event_type == "admin.trust_override")
                )
            )
            .scalars()
            .one()
        )
        assert event.weight == 2.5
        assert event.direction == "increase"


async def test_double_drain_is_idempotent():
    async with db_base.async_session_factory() as s:
        user = await _register_user(s, "+2348100000004", "flow4@example.com")
        otp = await _get_otp(f"otp:phone_verify:{user.id}")
        await verify_phone(user.id, otp, s)
        await s.commit()

        assert await _drain(s) == 1
        # The recalc enqueues a trust.score_changed.v1 follow-up (M4); the
        # second drain consumes it, the third finds nothing new.
        assert await _drain(s) == 1
        assert await _drain(s) == 0

        profile = (await s.execute(_profile_select(user.id))).scalar_one()
        assert profile.overall_trust_index == 0.25
