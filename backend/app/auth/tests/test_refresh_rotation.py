"""Refresh-token rotation: the rotated token must link to its successor.

M2 in docs/CODE_REVIEW_FINDINGS.md: `token.replaced_by` was assigned before
flush, when the successor's id was still None, so the audit chain was always
NULL. Rotation still revoked on reuse, but the chain was broken.
"""

import uuid

import pytest
from sqlalchemy import select

from app.auth.models import RefreshToken
from app.auth.service import login, register, rotate_refresh_token
from app.db.base import async_session_factory


async def _make_user_with_session() -> tuple[uuid.UUID, str]:
    async with async_session_factory() as session:
        user = await register(
            full_name="Rotate Test",
            phone=f"+23475{uuid.uuid4().hex[:9]}",
            email=f"rotate{uuid.uuid4().hex[:10]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        user_id, phone = user.id, user.phone
    async with async_session_factory() as session:
        _, _, refresh_token, _ = await login(
            phone, "1234", None, None, None, session
        )
        await session.commit()
    return user_id, refresh_token


@pytest.mark.asyncio
async def test_rotation_links_replaced_by_chain():
    user_id, refresh1 = await _make_user_with_session()

    async with async_session_factory() as session:
        _, refresh2 = await rotate_refresh_token(refresh1, session)
        await session.commit()

    async with async_session_factory() as session:
        tokens = list(
            (
                await session.execute(
                    select(RefreshToken)
                    .where(RefreshToken.user_id == user_id)
                    .order_by(RefreshToken.issued_at)
                )
            ).scalars()
        )
        assert len(tokens) == 2
        old, new = tokens
        assert old.status == "rotated"
        assert new.status == "active"
        # M2: the chain link must point at the actual successor id.
        assert old.replaced_by == new.id
        assert new.replaced_by is None

    # The chain is functional: using the successor rotates again and links on.
    async with async_session_factory() as session:
        _, refresh3 = await rotate_refresh_token(refresh2, session)
        await session.commit()

    async with async_session_factory() as session:
        tokens = list(
            (
                await session.execute(
                    select(RefreshToken)
                    .where(RefreshToken.user_id == user_id)
                    .order_by(RefreshToken.issued_at)
                )
            ).scalars()
        )
        assert len(tokens) == 3
        assert tokens[1].replaced_by == tokens[2].id
