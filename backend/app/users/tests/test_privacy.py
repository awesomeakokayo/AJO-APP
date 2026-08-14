"""Privacy endpoints: notification preferences, data export, account deletion."""

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.auth.models import AuditLog, RefreshToken, User
from app.db.base import async_session_factory
from app.users.models import SecurityEvent, UserPreference
from app.wallet.service import create_wallet, credit_wallet

from .conftest import _ACTIVE


class TestPreferences:
    async def test_defaults_returned_for_new_user(self, client, authenticated_me):
        resp = await client.get("/users/me/preferences")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body == {
            "email_notifications": True,
            "sms_notifications": True,
            "push_notifications": True,
            "marketing_opt_in": False,
        }

    async def test_patch_persists_and_round_trips(self, client, authenticated_me):
        resp = await client.patch(
            "/users/me/preferences",
            json={
                "email_notifications": False,
                "marketing_opt_in": True,
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["email_notifications"] is False
        assert resp.json()["marketing_opt_in"] is True

        resp = await client.get("/users/me/preferences")
        assert resp.json() == {
            "email_notifications": False,
            "sms_notifications": True,
            "push_notifications": True,
            "marketing_opt_in": True,
        }

        async with async_session_factory() as session:
            row = (
                await session.execute(
                    select(UserPreference).where(UserPreference.user_id == authenticated_me.id)
                )
            ).scalar_one()
            assert row.email_notifications is False
            assert row.sms_notifications is True

    async def test_preferences_require_auth(self, client):
        _ACTIVE["user"] = None
        resp = await client.get("/users/me/preferences")
        assert resp.status_code == 401


class TestDataExport:
    async def test_export_shape(self, client, authenticated_me):
        resp = await client.post("/users/me/data-export")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["profile"]["email"] == authenticated_me.email
        assert body["profile"]["status"] in {"active", "pending_verification"}
        assert set(body) >= {
            "exported_at",
            "profile",
            "trust",
            "verifications",
            "preferences",
            "roles",
            "wallets",
            "contribution_obligations",
            "circles",
            "memberships",
            "payouts",
        }
        assert isinstance(body["circles"], list)
        assert isinstance(body["memberships"], list)
        assert isinstance(body["payouts"], list)
        assert body["preferences"]["marketing_opt_in"] is False


class TestAccountDeletion:
    async def test_deletes_when_wallet_empty(
        self, client, authenticated_me, db
    ):
        async with async_session_factory() as session:
            session.add(
                RefreshToken(
                    user_id=authenticated_me.id,
                    token_hash=uuid.uuid4().hex,
                    family_id=uuid.uuid4(),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                    status="active",
                )
            )
            await session.commit()

        resp = await client.post("/users/me/delete-account")
        assert resp.status_code == 204, resp.text

        async with async_session_factory() as session:
            user = await session.get(User, authenticated_me.id)
            assert user.status == "deactivated"

            token = (
                await session.execute(
                    select(RefreshToken).where(
                        RefreshToken.user_id == authenticated_me.id
                    )
                )
            ).scalar_one()
            assert token.status == "revoked"

            audit = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "user.account_deletion_requested",
                        AuditLog.user_id == authenticated_me.id,
                    )
                )
            ).scalar_one_or_none()
            assert audit is not None

            event = (
                await session.execute(
                    select(SecurityEvent).where(
                        SecurityEvent.event_type == "account_deletion_requested",
                        SecurityEvent.user_id == authenticated_me.id,
                    )
                )
            ).scalar_one_or_none()
            assert event is not None
            assert event.triggered_step_up == "pending"

    async def test_refuses_when_funds_present(self, client, authenticated_me):
        async with async_session_factory() as session:
            _, created = await create_wallet(session, authenticated_me.id)
            assert created
            await credit_wallet(
                session,
                user_id=authenticated_me.id,
                amount_kobo=500_000,
                description="seed",
            )
            await session.commit()

        resp = await client.post("/users/me/delete-account")
        assert resp.status_code == 400, resp.text

        async with async_session_factory() as session:
            user = await session.get(User, authenticated_me.id)
            assert user.status != "deactivated"

    async def test_refuses_with_open_obligations_in_active_circle(
        self, client, authenticated_me
    ):
        """A member with unpaid obligations in an active circle cannot
        deactivate and strand the circle's payouts."""
        from decimal import Decimal

        from app.contributions.tests.conftest import make_plan, make_user

        async with async_session_factory() as session:
            partner = await make_user(session, "Partner")
            circle, memberships = await make_plan(
                session, [authenticated_me, partner], amount=Decimal("10000.00")
            )
            await session.commit()

        resp = await client.post("/users/me/delete-account")
        assert resp.status_code == 400, resp.text

        async with async_session_factory() as session:
            user = await session.get(User, authenticated_me.id)
            assert user.status != "deactivated"