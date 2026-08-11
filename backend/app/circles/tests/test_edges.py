"""Edge-path coverage for circles service, repository and subscriber.

Covers branches not hit by the main happy-path suites: invite errors,
wrong-state guards, capacity/waitlist, accept-rules guards, exit-review
denials, payout guards, low-level repository helpers and event-bus wiring.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete

from app.auth.service import register
from app.circles import repository as repo
from app.circles import service as svc
from app.circles import subscriber
from app.circles.constants import (
    CIRCLE_STATUS_ACTIVE,
    CIRCLE_STATUS_CANCELLED,
    CIRCLE_STATUS_READY,
    MEMBERSHIP_COMPLETED,
    MEMBERSHIP_LEFT,
    MEMBERSHIP_REMOVED,
    MEMBERSHIP_REQUESTED,
    MEMBERSHIP_ROLE_MEMBER,
)
from app.circles.models import CircleMembership, CircleRules, ContributionSchedule
from app.circles.schemas import (
    CircleCreateRequest,
    CircleEditRequest,
    ExitRequestCreate,
    InvitationGenerateRequest,
    JoinDecisionRequest,
    JoinRequestCreate,
    RulesAcceptRequest,
)
from app.db import base as db_base
from app.shared.events import (
    DomainEvent,
    clear_subscribers,
    count_subscribers,
    publish,
)


# ------------------------------------------------------------------ helpers


def _create_payload(**overrides):
    payload = {
        "name": "Edge Circle",
        "circle_type": "private",
        "contribution_amount": 3000,
        "frequency": "monthly",
        "min_members": 3,
        "max_members": 3,
        "payout_order": "entry_order",
    }
    payload.update(overrides)
    return CircleCreateRequest(**payload)


async def _reg(session, idx: int, name: str = "Edge"):
    return await register(
        full_name=f"{name} {idx}",
        phone=f"+977920{1000000 + idx:07d}",
        email=f"{name.lower()}{idx}@example.com",
        pin="1234",
        request_id=None,
        ip_address=None,
        session=session,
    )


async def _new_circle(session, org, **overrides):
    return await svc.create_circle(session, org, _create_payload(**overrides))


async def _add_member(session, org, circle, idx: int, name: str):
    member = await _reg(session, idx, name)
    inv = await svc.generate_invitation(session, org, circle, InvitationGenerateRequest())
    await svc.redeem_invitation(session, member, inv.code)
    req = await repo.get_open_join_request(session, circle.id, member.id)
    await svc.decide_join_request(session, org, req, JoinDecisionRequest(decision="approve"))
    await svc.accept_rules(session, member, circle, RulesAcceptRequest(accept=True))
    return member


async def _active_circle(session, org_idx: int, member_idx: int):
    """Build a 3-member active circle (org + two invitees)."""
    org = await _reg(session, org_idx, "Org")
    circle = await _new_circle(session, org)
    await _add_member(session, org, circle, member_idx, "Alice")
    member = await _add_member(session, org, circle, member_idx + 1, "Bob")
    await svc.mark_ready(session, org, circle)
    await svc.activate_circle(session, org, circle)
    return circle, org, member


# ------------------------------------------------------ lifecycle state guards


async def test_mark_ready_requires_forming_state():
    from app.circles.exceptions import CircleNotInState

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 1)
        circle = await _new_circle(s, org)  # draft
        with pytest.raises(CircleNotInState):
            await svc.mark_ready(s, org, circle)


async def test_archive_and_complete_state_guards():
    from app.circles.exceptions import CircleNotInState

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 2)
        circle = await _new_circle(s, org)  # draft
        with pytest.raises(CircleNotInState):
            await svc.archive_circle(s, org, circle)
        with pytest.raises(CircleNotInState):
            await svc.complete_circle(s, org, circle)


async def test_bad_transition_raises():
    from app.circles.constants import CIRCLE_STATUS_COMPLETED, CIRCLE_STATUS_READY
    from app.circles.exceptions import IllegalCircleTransition

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 3)
        circle = await _new_circle(s, org)
        with pytest.raises(IllegalCircleTransition):
            svc._transition(circle, CIRCLE_STATUS_COMPLETED)  # draft -> completed invalid
        with pytest.raises(IllegalCircleTransition):
            svc._transition(circle, CIRCLE_STATUS_READY)  # draft -> ready invalid


async def test_generate_invitation_locked_for_ready_circle():
    from app.circles.exceptions import CircleEditingLocked

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 4)
        circle = await _new_circle(s, org)
        circle.status = CIRCLE_STATUS_READY  # bypass quorum
        await s.flush()
        with pytest.raises(CircleEditingLocked):
            await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())


async def test_unique_code_exhaustion(monkeypatch):
    from app.core.exceptions import BadRequestException as CirclesBadRequest

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 5)
        await _new_circle(s, org)
        monkeypatch.setattr(svc.secrets, "choice", lambda seq: "A")  # all codes collide

        async def _collide(*a, **k):
            return object()

        monkeypatch.setattr(repo, "get_invitation_by_code", _collide)
        with pytest.raises(CirclesBadRequest, match="unique invitation code"):
            await svc._unique_code(s)


async def test_edit_circle_all_fields():
    async with db_base.async_session_factory() as s:
        org = await _reg(s, 6)
        circle = await _new_circle(s, org)
        edited = await svc.edit_circle(
            s,
            org,
            circle,
            CircleEditRequest(
                name="Edited Edge",
                description="updated desc",
                max_members=5,
                contribution_amount=4500,
            ),
        )
        assert edited.name == "Edited Edge"
        assert edited.description == "updated desc"
        assert edited.max_members == 5
        assert float(edited.contribution_amount) == 4500.0


async def test_activate_requires_quorum():
    from app.circles.exceptions import CircleNotFormed

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 7)
        circle = await _new_circle(s, org)  # organizer alone (min 3)
        circle.status = CIRCLE_STATUS_READY
        await s.flush()
        with pytest.raises(CircleNotFormed):
            await svc.activate_circle(s, org, circle)


# -------------------------------------------------------------- invites & joins


async def test_seed_schedule_cycle_is_idempotent():
    async with db_base.async_session_factory() as s:
        circle, _, _ = await _active_circle(s, 8, 9)
        fresh = await svc._seed_schedule_cycle(s, circle, cycle=1)
        assert fresh == []  # every member already has a cycle-1 row


async def test_redeem_invitation_error_codes():
    from app.circles.exceptions import (
        InvitationCodeInactive,
        InvitationExpired,
        InvitationNotFound,
    )

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 11)
        circle = await _new_circle(s, org)
        inv = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())

        stranger = await _reg(s, 12)
        with pytest.raises(InvitationNotFound):
            await svc.redeem_invitation(s, stranger, "ZZZZZZZZ")

        member = await _reg(s, 13)
        await svc.redeem_invitation(s, member, inv.code)

        inv.status = "used"
        await s.flush()
        late = await _reg(s, 14)
        with pytest.raises(InvitationCodeInactive):
            await svc.redeem_invitation(s, late, inv.code)

        stale = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
        stale.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        await s.flush()
        with pytest.raises(InvitationExpired):
            await svc.redeem_invitation(s, late, stale.code)


async def test_join_duplicate_and_wrong_state():
    from app.circles.exceptions import CircleNotInState, DuplicateJoinRequest

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 15)
        circle = await _new_circle(s, org, circle_type="public")
        member = await _reg(s, 16)
        await svc.request_join(s, member, circle, JoinRequestCreate())
        with pytest.raises(DuplicateJoinRequest):
            await svc.request_join(s, member, circle, JoinRequestCreate())

        circle.status = CIRCLE_STATUS_CANCELLED
        await s.flush()
        late = await _reg(s, 17)
        with pytest.raises(CircleNotInState):
            await svc.request_join(s, late, circle, JoinRequestCreate())


async def test_request_join_private_rejected():
    from app.core.exceptions import BadRequestException as CirclesBadRequest

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 18)
        circle = await _new_circle(s, org)  # private by default
        member = await _reg(s, 19)
        with pytest.raises(CirclesBadRequest, match="public"):
            await svc.request_join(s, member, circle, JoinRequestCreate())


async def test_request_join_capacity_reached(monkeypatch):
    from app.circles.exceptions import CircleCapacityReached

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 20)
        circle = await _new_circle(s, org, circle_type="public")

        async def _full(*a, **k):
            return 99

        monkeypatch.setattr(repo, "count_occupied_slots", _full)
        with pytest.raises(CircleCapacityReached):
            await svc.request_join(s, await _reg(s, 21), circle, JoinRequestCreate())


# ----------------------------------------------------------- join request decisions


async def test_decide_waitlist_then_approved():
    async with db_base.async_session_factory() as s:
        org = await _reg(s, 22)
        circle = await _new_circle(s, org)
        member, _ = await _invited_member(s, org, circle, 23)

        req = await repo.get_open_join_request(s, circle.id, member.id)
        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="waitlist"))
        assert req.status == "waitlisted"

        # waitlisted applications may still be approved later
        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="approve"))
        assert req.status == "approved"
        await s.flush()
        assert await repo.get_membership(s, circle.id, member.id) is not None


async def test_approve_respects_capacity(monkeypatch):
    async with db_base.async_session_factory() as s:
        org = await _reg(s, 24)
        circle = await _new_circle(s, org)
        member, _ = await _invited_member(s, org, circle, 25)
        req = await repo.get_open_join_request(s, circle.id, member.id)

        async def _full(*a, **k):
            return circle.max_members

        monkeypatch.setattr(repo, "count_occupied_slots", _full)
        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="approve"))
        assert req.status == "waitlisted"


async def test_decide_join_request_not_pending_and_unknown():
    from app.core.exceptions import BadRequestException as CirclesBadRequest

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 26)
        circle = await _new_circle(s, org)
        member, _ = await _invited_member(s, org, circle, 27)
        req = await repo.get_open_join_request(s, circle.id, member.id)

        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="reject"))
        with pytest.raises(CirclesBadRequest, match="no longer pending"):
            await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="approve"))

        member2, _ = await _invited_member(s, org, circle, 28)
        req2 = await repo.get_open_join_request(s, circle.id, member2.id)
        with pytest.raises(CirclesBadRequest, match="Unknown decision"):
            await svc.decide_join_request(s, org, req2, JoinDecisionRequest(decision="banana"))


async def _invited_member(session, org, circle, idx: int, name: str = "Invitee"):
    member = await _reg(session, idx, name)
    inv = await svc.generate_invitation(session, org, circle, InvitationGenerateRequest())
    await svc.redeem_invitation(session, member, inv.code)
    return member, inv


# --------------------------------------------------------------- accept rules


async def test_accept_rules_reject_and_missing():
    from app.core.exceptions import BadRequestException as CirclesBadRequest
    from app.circles.exceptions import RulesNotAccepted

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 31)
        circle = await _new_circle(s, org)
        _, member = await _approved_member(s, org, circle, 32)

        with pytest.raises(RulesNotAccepted):
            await svc.accept_rules(s, member, circle, RulesAcceptRequest(accept=False))

        await s.execute(delete(CircleRules).where(CircleRules.circle_id == circle.id))
        await s.flush()
        with pytest.raises(CirclesBadRequest, match="missing"):
            await svc.accept_rules(s, member, circle, RulesAcceptRequest(accept=True))


async def test_accept_rules_not_a_member():
    from app.circles.exceptions import NotAMember

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 33)
        circle = await _new_circle(s, org)
        member = await _reg(s, 34)
        with pytest.raises(NotAMember):
            await svc.accept_rules(s, member, circle, RulesAcceptRequest(accept=True))


async def _approved_member(session, org, circle, idx: int):
    member = await _reg(session, idx)
    inv = await svc.generate_invitation(session, org, circle, InvitationGenerateRequest())
    await svc.redeem_invitation(session, member, inv.code)
    req = await repo.get_open_join_request(session, circle.id, member.id)
    await svc.decide_join_request(session, org, req, JoinDecisionRequest(decision="approve"))
    return circle, member


# ------------------------------------------------------------------ exits


async def test_decide_exit_guards_and_payout_gate():
    from app.circles.exceptions import ExitNotAllowed, MembershipNotFound

    async with db_base.async_session_factory() as s:
        circle, org, bob = await _active_circle(s, 35, 36)

        # unknown member
        with pytest.raises(MembershipNotFound):
            await svc.decide_exit(s, org, circle, uuid4(), "approve")

        # paid member cannot be exit-approved during active
        bob_mem = await repo.get_membership(s, circle.id, bob.id)
        await svc.mark_membership_payout_received(s, circle, bob_mem, Decimal("3000"))
        await s.flush()
        with pytest.raises(ExitNotAllowed, match="payout"):
            await svc.decide_exit(s, org, circle, bob.id, "approve")


async def test_decide_exit_non_acquiring_member():
    from app.circles.exceptions import ExitNotAllowed

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 37)
        circle = await _new_circle(s, org)
        member, _ = await _invited_member(s, org, circle, 38)
        req = await repo.get_open_join_request(s, circle.id, member.id)
        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="reject"))
        with pytest.raises(ExitNotAllowed, match="acquiring"):
            await svc.decide_exit(s, org, circle, member.id, "approve")


async def test_remove_member_guards():
    from app.core.exceptions import BadRequestException as CirclesBadRequest
    from app.circles.exceptions import CircleEditingLocked, MembershipNotFound

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 39)
        circle = await _new_circle(s, org)
        with pytest.raises(CirclesBadRequest, match="self"):
            await svc.remove_member(s, org, circle, org.id)
        with pytest.raises(MembershipNotFound):
            await svc.remove_member(s, org, circle, uuid4())
        circle.status = CIRCLE_STATUS_ACTIVE
        await s.flush()
        with pytest.raises(CircleEditingLocked):
            await svc.remove_member(s, org, circle, uuid4())


async def test_mark_payout_defensive_guard():
    from app.circles.exceptions import MembershipNotFound

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 40)
        circle_a = await _new_circle(s, org)
        circle_b = await _new_circle(s, org, name="Other Edge Circle")
        member = await _reg(s, 41)
        membership_b = CircleMembership(
            circle_id=circle_b.id,
            user_id=member.id,
            role=MEMBERSHIP_ROLE_MEMBER,
            status=MEMBERSHIP_REQUESTED,
        )
        s.add(membership_b)
        await s.flush()
        with pytest.raises(MembershipNotFound):
            await svc.mark_membership_payout_received(s, circle_a, membership_b, Decimal("3000"))


# -------------------------------------------------- redeem: extra error paths


async def test_redeem_duplicate_membership_and_request():
    from app.circles.exceptions import DuplicateJoinRequest, DuplicateMembership

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 60)
        circle = await _new_circle(s, org)
        inv = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
        member = await _reg(s, 61)
        await svc.redeem_invitation(s, member, inv.code)

        # second redeem: membership already exists -> DuplicateMembership
        inv2 = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
        with pytest.raises(DuplicateMembership):
            await svc.redeem_invitation(s, member, inv2.code)

        # remove membership, keep the open join request -> DuplicateJoinRequest
        mem_row = await repo.get_membership(s, circle.id, member.id)
        await s.delete(mem_row)
        await s.flush()
        inv3 = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
        with pytest.raises(DuplicateJoinRequest):
            await svc.redeem_invitation(s, member, inv3.code)


async def test_redeem_circle_state_errors(monkeypatch):
    from app.circles.constants import CIRCLE_STATUS_ACTIVE, CIRCLE_STATUS_FORMING
    from app.circles.exceptions import InvitationCodeInactive, InvitationNotFound

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 62)
        circle = await _new_circle(s, org)
        inv = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())

        # invitation's circle no longer exists -> InvitationNotFound
        async def _missing_circle(*a, **k):
            return None

        real_get_circle = repo.get_circle
        monkeypatch.setattr(repo, "get_circle", _missing_circle)
        with pytest.raises(InvitationNotFound):
            await svc.redeem_invitation(s, await _reg(s, 63), inv.code)
        monkeypatch.setattr(repo, "get_circle", real_get_circle)

        # circle left the forming stage -> code inactive
        circle.status = CIRCLE_STATUS_FORMING
        await s.flush()
        inv2 = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
        circle.status = CIRCLE_STATUS_ACTIVE
        await s.flush()
        with pytest.raises(InvitationCodeInactive):
            await svc.redeem_invitation(s, await _reg(s, 64), inv2.code)


# ------------------------------------------------- request/accept join: extra


async def test_request_join_organizer_own_circle():
    from app.circles.exceptions import OrganizerCannotJoinOwnCircle

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 83)
        circle = await _new_circle(s, org, circle_type="public")
        with pytest.raises(OrganizerCannotJoinOwnCircle):
            await svc.request_join(s, org, circle, JoinRequestCreate())


async def test_decide_join_request_dangling_circle(monkeypatch):
    from app.circles.exceptions import JoinRequestNotFound

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 84)
        circle = await _new_circle(s, org)
        member, _ = await _invited_member(s, org, circle, 85)
        ghost_req = await repo.get_open_join_request(s, circle.id, member.id)

        # FK guarantees the request's circle exists in the DB; force a miss anyway
        async def _missing_circle(*a, **k):
            return None

        real_get_circle = repo.get_circle
        monkeypatch.setattr(repo, "get_circle", _missing_circle)
        with pytest.raises(JoinRequestNotFound):
            await svc.decide_join_request(
                s, org, ghost_req, JoinDecisionRequest(decision="approve")
            )
        monkeypatch.setattr(repo, "get_circle", real_get_circle)


async def test_accept_rules_twice_rejected():
    from app.core.exceptions import BadRequestException as CirclesBadRequest

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 84)
        circle = await _new_circle(s, org)
        member, _ = await _invited_member(s, org, circle, 85)
        req = await repo.get_open_join_request(s, circle.id, member.id)
        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="approve"))
        await svc.accept_rules(s, member, circle, RulesAcceptRequest(accept=True))
        # membership is now pending -> cannot accept again
        with pytest.raises(CirclesBadRequest, match="approved"):
            await svc.accept_rules(s, member, circle, RulesAcceptRequest(accept=True))


# -------------------------------------------------------------------- exits


async def test_request_exit_guards():
    from app.circles.constants import CIRCLE_STATUS_CANCELLED, CIRCLE_STATUS_READY
    from app.circles.exceptions import ExitNotAllowed, NotAMember

    async with db_base.async_session_factory() as s:
        org = await _reg(s, 86)
        circle = await _new_circle(s, org)

        # not a member at all -> NotAMember
        with pytest.raises(NotAMember):
            await svc.request_exit(s, await _reg(s, 87), circle, ExitRequestCreate())

        # membership exists but circle is ready and member not acquiring -> NotAMember
        member, _ = await _invited_member(s, org, circle, 88)
        circle.status = CIRCLE_STATUS_READY
        await s.flush()
        with pytest.raises(NotAMember):
            await svc.request_exit(s, member, circle, ExitRequestCreate())

        # member in a cancelled circle -> ExitNotAllowed
        circle.status = CIRCLE_STATUS_CANCELLED
        await s.flush()
        with pytest.raises(ExitNotAllowed):
            await svc.request_exit(s, member, circle, ExitRequestCreate())


async def test_decide_exit_reject_branch():
    async with db_base.async_session_factory() as s:
        circle, org, bob = await _active_circle(s, 89, 90)
        mem = await svc.decide_exit(s, org, circle, bob.id, "reject")
        assert mem.status != "left"  # reject only audits; membership stays


# ------------------------------------------------------------------ repository edges


async def test_repository_helper_edges():
    async with db_base.async_session_factory() as s:
        org = await _reg(s, 41)
        circle = await _new_circle(s, org)

        inv = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
        assert (await repo.get_invitation(s, inv.id)) is not None
        assert (await repo.get_invitation_by_code(s, inv.code)) is not None
        assert (await repo.get_circle_by_code(s, inv.code)) == circle
        assert (await repo.get_circle_by_code(s, "NOPE")) is None
        assert (await repo.get_pending_invitation_for_circle(s, circle.id)) is not None
        assert (
            await repo.get_pending_invitation_for_user(s, circle.id, org.id) is None
        )  # claimed only at redeem

        member, _ = await _invited_member(s, org, circle, 42)
        mem = await repo.get_membership(s, circle.id, member.id)
        assert (await repo.get_membership_by_id(s, mem.id)).id == mem.id
        assert (await repo.latest_membership_for_user(s, member.id)).id == mem.id
        assert len(await repo.get_memberships(s, circle.id)) == 2  # org pending + invitee
        contributing = await repo.get_contributing_memberships(s, circle.id)
        assert [m.user_id for m in contributing] == [org.id]

        req = await repo.get_open_join_request(s, circle.id, member.id)
        assert (await repo.get_join_request(s, req.id)).id == req.id
        requested = await repo.list_join_requests(s, circle.id, status="requested")
        assert [r.id for r in requested] == [req.id]
        assert await repo.list_join_requests(s, circle.id, status="approved") == []

        sched = ContributionSchedule(
            circle_id=circle.id,
            membership_id=mem.id,
            cycle=1,
            due_date=datetime.now(timezone.utc),
            amount=Decimal("3000"),
        )
        s.add(sched)
        await s.flush()
        assert (await repo.get_member_schedule(s, mem.id, 1)) is sched
        assert await repo.get_member_schedule(s, mem.id, 2) is None
        assert [r.id for r in await repo.list_schedules(s, circle.id, cycle=1)] == [sched.id]

        assert repo.finalize_membership_status(mem) == MEMBERSHIP_COMPLETED
        mem.status = MEMBERSHIP_LEFT
        assert repo.finalize_membership_status(mem) == MEMBERSHIP_LEFT
        repo.mark_membership_terminated(mem, reason="left")
        assert mem.status == MEMBERSHIP_LEFT
        repo.mark_membership_terminated(mem, reason="other")
        assert mem.status == MEMBERSHIP_REMOVED

        assert await repo.get_rules(s, circle.id, version=1) is not None
        assert await repo.get_rules(s, circle.id, version=99) is None
        assert await repo.get_latest_rules_version(s, circle.id) == 1
        assert await repo.get_settings(s, circle.id) is not None
        assert await repo.get_open_exit_review(s, circle.id, mem.id) is None
        assert isinstance(repo._now(), datetime)  # internal util used by terminal rows


# ------------------------------------------------------------------ subscribers


def test_register_circle_subscribers_covers_every_event():
    from app.circles.events import ALL_CIRCLE_EVENTS, event_type_with_version

    clear_subscribers()
    n = subscriber.register_circle_subscribers()
    assert n == len(ALL_CIRCLE_EVENTS)
    assert count_subscribers() == len(ALL_CIRCLE_EVENTS)
    assert set(subscriber.SUBSCRIBED_EVENT_TYPES) == {
        event_type_with_version(b) for b in ALL_CIRCLE_EVENTS
    }


async def test_circle_event_log_subscriber_runs():
    from app.circles.events import ALL_CIRCLE_EVENTS, event_type_with_version

    clear_subscribers()
    subscriber.register_circle_subscribers()
    event = DomainEvent.build(
        type=event_type_with_version(ALL_CIRCLE_EVENTS[0]),
        actor="user-1",
        source="tests",
        user_id="user-1",
        correlation_id="test-1",
    )
    await publish(event)  # must not raise; writes a log line via _log_only
    clear_subscribers()
