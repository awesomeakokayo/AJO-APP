"""Shared test configuration.

Forces the Windows selector event-loop policy so redis-py asyncio can connect
(the default Proactor loop times out the asyncio TCP transport), and exposes
shared fixtures bound to the live PostgreSQL + Redis stack.
"""

import asyncio
import os
import sys

import pytest

if sys.platform == "win32" and hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

os.environ.setdefault("SQLALCHEMY_POOL_DISABLED", "1")


@pytest.fixture(scope="session")
async def db_session():
    from app.db.base import async_session_factory

    async with async_session_factory() as session:
        yield session
        await session.rollback()
        await session.close()


@pytest.fixture
async def clean_tables():
    from app.db.base import async_session_factory
    from sqlalchemy import text

    async def _clean():
        async with async_session_factory() as session:
            await session.execute(
                text(
                    "TRUNCATE outbox_events, security_events, trust_events, audit_logs,"
                    " wallet_audits, settlements, holds, ledger_entries,"
                    " transactions, ledger_accounts, wallets,"
                    " contribution_schedules, circle_activities, circle_audits,"
                    " circle_settings, circle_rules, circle_invitations,"
                    " circle_join_requests, circle_memberships, circles,"
                    " refresh_tokens, devices, verifications, credentials, trust_profiles,"
                    " user_roles, roles, users CASCADE"
                )
            )
            await session.commit()

    await _clean()
    yield _clean