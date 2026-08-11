"""Unit tests for the circles permission guards (no database required)."""

import pytest
from types import SimpleNamespace

from app.circles import permissions
from app.circles.constants import (
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_PENDING,
    MEMBERSHIP_REQUESTED,
)
from app.circles.exceptions import NotActiveMember, NotAMember, NotOrganizer


def _circle(organizer_id="org-1", type_="private", max_members=5, id_=None):
    return SimpleNamespace(
        id=id_ or organizer_id, organizer_id=organizer_id, type=type_, max_members=max_members
    )


def _user(user_id="user-1"):
    return SimpleNamespace(id=user_id)


def _membership(status=MEMBERSHIP_PENDING, user_id="user-1"):
    return SimpleNamespace(status=status, user_id=user_id)


@pytest.mark.asyncio
async def test_ensure_organizer_ok_and_denied(monkeypatch):
    circle = _circle()
    await permissions.ensure_organizer(None, circle, _user("org-1"))
    with pytest.raises(NotOrganizer):
        await permissions.ensure_organizer(None, circle, _user("someone-else"))


@pytest.mark.asyncio
async def test_get_actor_membership_ok_and_denied(monkeypatch):
    async def fake_get_membership(session, circle_id, user_id):
        return _membership() if user_id == "user-1" else None

    monkeypatch.setattr(permissions.repo, "get_membership", fake_get_membership)
    membership = await permissions.get_actor_membership(None, _circle(), _user("user-1"))
    assert membership.status == MEMBERSHIP_PENDING
    with pytest.raises(NotAMember):
        await permissions.get_actor_membership(None, _circle(), _user("ghost"))


@pytest.mark.asyncio
async def test_ensure_active_member(monkeypatch):
    async def fake_get_membership(session, circle_id, user_id):
        return _membership(status=status_for.get(user_id, MEMBERSHIP_ACTIVE))

    monkeypatch.setattr(permissions.repo, "get_membership", fake_get_membership)
    status_for = {"pending": MEMBERSHIP_PENDING, "requested": MEMBERSHIP_REQUESTED}

    ok = await permissions.ensure_active_member(None, _circle(), _user("pending"))
    assert ok.status == MEMBERSHIP_PENDING
    with pytest.raises(NotActiveMember):
        await permissions.ensure_active_member(None, _circle(), _user("requested"))


@pytest.mark.asyncio
async def test_ensure_can_view(monkeypatch):
    async def fake_get_membership(session, circle_id, user_id):
        return _membership()

    monkeypatch.setattr(permissions.repo, "get_membership", fake_get_membership)

    result = await permissions.ensure_can_view(None, _circle(type_="public"), _user())
    assert result is None

    result = await permissions.ensure_can_view(None, _circle(type_="private"), _user())
    assert result is not None


@pytest.mark.asyncio
async def test_ensure_member_or_organizer(monkeypatch):
    async def fake_get_membership(session, circle_id, user_id):
        return None if user_id == "ghost" else _membership()

    monkeypatch.setattr(permissions.repo, "get_membership", fake_get_membership)

    await permissions.ensure_member_or_organizer(
        None, _circle(organizer_id="org-1"), _user("org-1")
    )
    await permissions.ensure_member_or_organizer(None, _circle(), _user("user-1"))
    with pytest.raises(NotAMember):
        await permissions.ensure_member_or_organizer(None, _circle(), _user("ghost"))


def test_requires_max_slots_and_occupied_status():
    circle = _circle(max_members=5)
    assert permissions.requires_max_slots(circle, 4) is True
    assert permissions.requires_max_slots(circle, 5) is False
    assert permissions.requires_max_slots(circle, 4, by=2) is False
    assert permissions.is_occupied_status(MEMBERSHIP_ACTIVE) is True
    assert permissions.is_occupied_status("left") is False


@pytest.mark.asyncio
async def test_member_slot_open(monkeypatch):
    async def fake_count(session, circle_id, **kwargs):
        return 5 if circle_id == "full" else 2

    monkeypatch.setattr(permissions.repo, "count_occupied_slots", fake_count)
    assert await permissions.member_slot_open(None, _circle(max_members=5)) is True
    assert await permissions.member_slot_open(None, _circle(max_members=5, id_="full")) is False
