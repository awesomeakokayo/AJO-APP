"""Permission/ownership checks for circle operations.

Reusable async guards that raise a circles exception on failure. They compose
cleanly with the FastAPI dependency layer (see app.circles.router).
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.circles import repository as repo
from app.circles.constants import (
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_PENDING,
    OCCUPIED_MEMBERSHIP_STATUSES,
)
from app.circles.exceptions import NotActiveMember, NotAMember, NotOrganizer
from app.circles.models import Circle, CircleMembership


async def ensure_organizer(session: AsyncSession, circle: Circle, actor: User) -> None:
    """Raise unless `actor` is the circle organizer."""
    if circle.organizer_id != actor.id:
        raise NotOrganizer()


async def get_actor_membership(
    session: AsyncSession, circle: Circle, actor: User
) -> CircleMembership:
    """Return the actor's membership; raise if they don't hold one."""
    membership = await repo.get_membership(session, circle.id, actor.id)
    if membership is None:
        raise NotAMember("You are not a member of this circle")
    return membership


async def ensure_active_member(
    session: AsyncSession, circle: Circle, actor: User
) -> CircleMembership:
    """Return the actor's membership, requiring an active/pending status."""
    membership = await get_actor_membership(session, circle, actor)
    if membership.status not in (MEMBERSHIP_ACTIVE, MEMBERSHIP_PENDING):
        raise NotActiveMember(f"Membership status is '{membership.status}'")
    return membership


async def ensure_can_view(
    session: AsyncSession, circle: Circle, actor: User
) -> CircleMembership | None:
    """Anyone may view public circle metadata; membership required for detail."""
    if circle.type == "public":
        return None
    return await get_actor_membership(session, circle, actor)


async def ensure_member_or_organizer(session: AsyncSession, circle: Circle, actor: User) -> None:
    if circle.organizer_id == actor.id:
        return
    await get_actor_membership(session, circle, actor)


def requires_max_slots(circle: Circle, occupied: int, by: int = 1) -> bool:
    return occupied + by <= circle.max_members


def is_occupied_status(status: str) -> bool:
    return status in OCCUPIED_MEMBERSHIP_STATUSES


async def member_slot_open(session: AsyncSession, circle: Circle) -> bool:
    occupied = await repo.count_occupied_slots(session, circle.id)
    return occupied < circle.max_members
