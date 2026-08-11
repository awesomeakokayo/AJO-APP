"""Integration tests: circles lifecycle, invitations, join requests, exits.

These exercise the live PostgreSQL stack through the service layer; they do
not hit HTTP. Outbox rows are inspected for the canonical event contract.
"""

import pytest
from sqlalchemy import select

from app.auth.service import register
from app.circles import repository as repo
from app.circles import service as svc
from app.circles.constants import (
    CIRCLE_STATUS_ACTIVE,
    CIRCLE_STATUS_ARCHIVED,
    CIRCLE_STATUS_CANCELLED,
    CIRCLE_STATUS_COMPLETED,
    CIRCLE_STATUS_DRAFT,
    CIRCLE_STATUS_FORMING,
    CIRCLE_STATUS_READY,
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_PENDING,
)
from app.circles.exceptions import (
    BadRequestException,
    CircleCapacityReached,
    CircleNotFormed,
    DuplicateInvitation,
    DuplicateJoinRequest,
    IllegalCircleTransition,
    InvitationCodeInactive,
    InvitationNotFound,
    NotOrganizer,
    OrganizerCannotJoinOwnCircle,
)
from app.circles.schemas import (
    CircleCreateRequest,
    ExitRequestCreate,
    InvitationGenerateRequest,
    JoinDecisionRequest,
    JoinRequestCreate,
    RulesAcceptRequest,
)
from app.db import base as db_base
from app.trust.models import OutboxEvent


class _User:
    def __init__(self, session, full_name, phone, email, pin="1234"):
        self.session = session
        self.full_name = full_name
        self.phone = phone
        self.email = email
        self.pin = pin
        self.id = None

    async def create(self):
        user = await register(
            full_name=self.full_name,
            phone=self.phone,
            email=self.email,
            pin=self.pin,
            ip_address=None,
            request_id=None,
            session=self.session,
        )
        await self.session.flush()
        self.id = user.id
        return user


async def _create_circle(session, organizer, **overrides):
    payload = {
        "name": "Savings Champions",
        "description": "Test circle",
        "circle_type": "private",
        "contribution_amount": 5000,
        "frequency": "monthly",
        "min_members": 3,
        "max_members": 5,
        "payout_order": "entry_order",
        "trust_minimum": 0,
        "currency": "NGN",
    }
    payload.update(overrides)
    return await svc.create_circle(session, organizer, CircleCreateRequest(**payload))


async def _make_invitation(session, organizer, circle, email=None):
    return await svc.generate_invitation(
        session, organizer, circle, InvitationGenerateRequest(invitee_email=email)
    )


async def _add_private_member(session, org, circle, phone, email):
    """Invite -> redeem -> approve -> accept rules; returns the member user."""
    inv = await _make_invitation(session, org, circle)
    member = _User(session, email.split("@")[0], phone, email)
    await member.create()
    await svc.redeem_invitation(session, member, inv.code)
    req = await repo.get_open_join_request(session, circle.id, member.id)
    await svc.decide_join_request(session, org, req, JoinDecisionRequest(decision="approve"))
    await svc.accept_rules(session, member, circle, RulesAcceptRequest(accept=True))
    return member


async def _outbox_types(session) -> list[str]:
    rows = (await session.execute(select(OutboxEvent))).scalars().all()
    return [r.event_type for r in rows]


# -------------------------------------------------------------------------- create


async def test_create_circle_draft_with_organizer_pending():
    async with db_base.async_session_factory() as s:
        organizer = _User(s, "Org", "+2348100000101", "org1@example.com")
        await organizer.create()

        circle = await _create_circle(s, organizer, name="First Circle")
        assert circle.status == CIRCLE_STATUS_DRAFT
        assert circle.organizer_id == organizer.id

        members = await repo.get_memberships(s, circle.id)
        assert len(members) == 1
        assert members[0].user_id == organizer.id
        assert members[0].status == MEMBERSHIP_PENDING

        rules = await repo.get_rules(s, circle.id)
        assert rules is not None
        assert rules.version == 1

        types = await _outbox_types(s)
        assert "circle.created.v1" in types


async def test_create_circle_rejects_bad_inputs():
    async with db_base.async_session_factory() as s:
        organizer = _User(s, "Org2", "+2348100000102", "org2@example.com")
        await organizer.create()

        with pytest.raises(BadRequestException):
            await _create_circle(s, organizer, frequency="fortnightly")


async def test_cannot_start_forming_twice():
    async with db_base.async_session_factory() as s:
        organizer = _User(s, "Org3", "+2348100000103", "org3@example.com")
        await organizer.create()
        circle = await _create_circle(s, organizer)
        await svc.start_forming(s, organizer, circle)
        with pytest.raises(IllegalCircleTransition):
            await svc.start_forming(s, organizer, circle)


async def test_mark_ready_requires_quorum():
    async with db_base.async_session_factory() as s:
        organizer = _User(s, "Org4", "+2348100000104", "org4@example.com")
        await organizer.create()
        circle = await _create_circle(s, organizer, min_members=5, max_members=5)
        await svc.start_forming(s, organizer, circle)
        with pytest.raises(CircleNotFormed):
            await svc.mark_ready(s, organizer, circle)


async def test_mark_ready_and_activate_full_flow():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org5", "+2348100000105", "org5@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)

        inv = await _make_invitation(s, org, circle)
        assert circle.status == CIRCLE_STATUS_FORMING
        assert inv.status == "active"
        assert len(inv.code) == 8

        await _add_private_member(s, org, circle, "+2348100000106", "m1@example.com")
        await _add_private_member(s, org, circle, "+2348100000107", "m2@example.com")

        await svc.mark_ready(s, org, circle)
        assert circle.status == CIRCLE_STATUS_READY

        await svc.activate_circle(s, org, circle)
        assert circle.status == CIRCLE_STATUS_ACTIVE
        assert circle.started_at is not None

        for m in await repo.get_memberships(s, circle.id):
            assert m.status == MEMBERSHIP_ACTIVE

        schedules = await repo.list_schedules(s, circle.id)
        assert len(schedules) == 3
        assert all(ph.amount == circle.contribution_amount for ph in schedules)

        types = await _outbox_types(s)
        for expected in (
            "circle.created.v1",
            "invitation.generated.v1",
            "join.requested.v1",
            "join.approved.v1",
            "member.joined.v1",
            "circle.activated.v1",
        ):
            assert expected in types


async def test_duplicate_invitation_for_same_email_rejected():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org6", "+2348100000108", "org6@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        await _make_invitation(s, org, circle, email="dup@example.com")
        with pytest.raises(DuplicateInvitation):
            await _make_invitation(s, org, circle, email="dup@example.com")


async def test_invitation_code_reuse_fails():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org7", "+2348100000109", "org7@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        inv = await _make_invitation(s, org, circle)

        m1 = _User(s, "M1", "+2348100000110", "m1x@example.com")
        await m1.create()
        await svc.redeem_invitation(s, m1, inv.code)

        m2 = _User(s, "M2", "+2348100000111", "m2x@example.com")
        await m2.create()
        with pytest.raises(InvitationCodeInactive):
            await svc.redeem_invitation(s, m2, inv.code)


async def test_invitation_bound_to_email_rejects_other_user():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org11", "+2348100000112", "org11@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        inv = await svc.generate_invitation(
            s,
            org,
            circle,
            InvitationGenerateRequest(invitee_email="target@example.com"),
        )
        stranger = _User(s, "Stranger", "+2348100000113", "stranger@example.com")
        await stranger.create()
        with pytest.raises(InvitationNotFound):
            await svc.redeem_invitation(s, stranger, inv.code)


async def test_organizer_cannot_redeem_own_invite():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org12", "+2348100000114", "org12@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        inv = await _make_invitation(s, org, circle)
        with pytest.raises(OrganizerCannotJoinOwnCircle):
            await svc.redeem_invitation(s, org, inv.code)


# --------------------------------------------------------------------- capacity


async def test_capacity_limit_blocks_join():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org8", "+2348100000115", "org8@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)
        await _add_private_member(s, org, circle, "+2348100000116", "cap1@example.com")
        await _add_private_member(s, org, circle, "+2348100000117", "cap2@example.com")

        inv3 = await _make_invitation(s, org, circle, email="cap3@example.com")
        m3 = _User(s, "M3cap", "+2348100000118", "cap3@example.com")
        await m3.create()
        with pytest.raises(CircleCapacityReached):
            await svc.redeem_invitation(s, m3, inv3.code)


async def test_duplicate_join_request_blocked():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org9", "+2348100000119", "org9@example.com")
        await org.create()
        circle = await _create_circle(s, org, circle_type="public")
        await svc.start_forming(s, org, circle)

        applicant = _User(s, "DupJ", "+2348100000120", "dupj@example.com")
        await applicant.create()
        await svc.request_join(s, applicant, circle, JoinRequestCreate())
        with pytest.raises(DuplicateJoinRequest):
            await svc.request_join(s, applicant, circle, JoinRequestCreate())


# ------------------------------------------------------------------------- exit


async def test_pre_activation_leave_is_free_exit():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org10", "+2348100000121", "org10@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        inv = await _make_invitation(s, org, circle)

        m1 = _User(s, "M1leave", "+2348100000122", "leave1@example.com")
        await m1.create()
        _, membership = await svc.redeem_invitation(s, m1, inv.code)

        await svc.request_exit(s, m1, circle, ExitRequestCreate(reason="changed my mind"))
        assert membership.status == "left"


async def test_exit_review_flow_ready_and_active():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org13", "+2348100000123", "org13@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)
        member = await _add_private_member(s, org, circle, "+2348100000124", "exit@example.com")
        await _add_private_member(s, org, circle, "+2348100000125", "exit2@example.com")
        await svc.mark_ready(s, org, circle)
        await svc.activate_circle(s, org, circle)

        membership = await repo.get_membership(s, circle.id, member.id)
        # Active + not yet paid out -> exit review request allowed.
        await svc.request_exit(s, member, circle, ExitRequestCreate(reason="relocating"))
        assert membership.status == MEMBERSHIP_ACTIVE

        with pytest.raises(NotOrganizer):
            await svc.decide_exit(s, member, circle, member.id, "approve")

        await svc.decide_exit(s, org, circle, member.id, "approve")
        assert membership.status == "left"


async def test_paid_out_member_cannot_request_exit():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org14", "+2348100000126", "org14@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)
        member = await _add_private_member(s, org, circle, "+2348100000127", "paid@example.com")
        await _add_private_member(s, org, circle, "+2348100000128", "paid2@example.com")
        await svc.mark_ready(s, org, circle)
        await svc.activate_circle(s, org, circle)

        membership = await repo.get_membership(s, circle.id, member.id)
        await svc.mark_membership_payout_received(s, circle, membership, 5000)

        from app.circles.exceptions import ExitNotAllowed

        with pytest.raises(ExitNotAllowed):
            await svc.request_exit(s, member, circle, ExitRequestCreate(reason="leave"))


# ---------------------------------------------------------------------- terminal


async def test_complete_and_archive():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org15", "+2348100000129", "org15@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)
        await _add_private_member(s, org, circle, "+2348100000130", "fin1@example.com")
        await _add_private_member(s, org, circle, "+2348100000131", "fin2@example.com")
        await svc.mark_ready(s, org, circle)
        await svc.activate_circle(s, org, circle)

        await svc.complete_circle(s, org, circle)
        assert circle.status == CIRCLE_STATUS_COMPLETED
        assert circle.completed_at is not None
        for m in await repo.get_memberships(s, circle.id):
            assert m.status == "completed"

        await svc.archive_circle(s, org, circle)
        assert circle.status == CIRCLE_STATUS_ARCHIVED

        types = await _outbox_types(s)
        assert "circle.completed.v1" in types
        assert "circle.archived.v1" in types


async def test_cancel_pre_activation_releases_members():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org16", "+2348100000132", "org16@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        await svc.cancel_circle(s, org, circle, reason="no interest")
        assert circle.status == CIRCLE_STATUS_CANCELLED
        for m in await repo.get_memberships(s, circle.id):
            assert m.status in ("left", "removed")


async def test_cannot_cancel_active_circle():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org17", "+2348100000133", "org17@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)
        await _add_private_member(s, org, circle, "+2348100000134", "act1@example.com")
        await _add_private_member(s, org, circle, "+2348100000135", "act2@example.com")
        await svc.mark_ready(s, org, circle)
        await svc.activate_circle(s, org, circle)

        from app.circles.exceptions import CircleNotInState

        with pytest.raises(CircleNotInState):
            await svc.cancel_circle(s, org, circle)


# ------------------------------------------------------------------ join requests


async def test_public_join_request_flow():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org18", "+2348100000136", "org18@example.com")
        await org.create()
        circle = await _create_circle(s, org, circle_type="public")
        await svc.start_forming(s, org, circle)

        applicant = _User(s, "Appl", "+2348100000137", "appl@example.com")
        await applicant.create()
        join = await svc.request_join(s, applicant, circle, JoinRequestCreate(message="hi"))
        assert join.status == "requested"

        req = await repo.get_open_join_request(s, circle.id, applicant.id)
        await svc.decide_join_request(
            s, org, req, JoinDecisionRequest(decision="waitlist", reason="full soon")
        )
        assert req.status == "waitlisted"

        await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="approve"))
        assert req.status == "approved"


async def test_private_circle_rejects_direct_join():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org19", "+2348100000138", "org19@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        await svc.start_forming(s, org, circle)

        applicant = _User(s, "Appl2", "+2348100000139", "appl2@example.com")
        await applicant.create()
        with pytest.raises(BadRequestException):
            await svc.request_join(s, applicant, circle, JoinRequestCreate())


async def test_join_request_reject_publishes_event():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org20", "+2348100000140", "org20@example.com")
        await org.create()
        circle = await _create_circle(s, org, circle_type="public")
        await svc.start_forming(s, org, circle)

        applicant = _User(s, "Appl3", "+2348100000141", "appl3@example.com")
        await applicant.create()
        join = await svc.request_join(s, applicant, circle, JoinRequestCreate())
        await svc.decide_join_request(
            s, org, join, JoinDecisionRequest(decision="reject", reason="not eligible")
        )
        types = await _outbox_types(s)
        assert "join.rejected.v1" in types


async def test_remove_member_during_formation():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org21", "+2348100000142", "org21@example.com")
        await org.create()
        circle = await _create_circle(s, org, min_members=3, max_members=3)
        member = await _add_private_member(s, org, circle, "+2348100000143", "rm@example.com")

        await svc.remove_member(s, org, circle, member.id)
        membership = await repo.get_membership(s, circle.id, member.id)
        assert membership.status in ("left", "removed")
        types = await _outbox_types(s)
        assert "member.removed.v1" in types


async def test_edit_circle_locked_after_forming():
    async with db_base.async_session_factory() as s:
        org = _User(s, "Org22", "+2348100000144", "org22@example.com")
        await org.create()
        circle = await _create_circle(s, org)
        await svc.start_forming(s, org, circle)

        from app.circles.exceptions import CircleEditingLocked
        from app.circles.schemas import CircleEditRequest

        with pytest.raises(CircleEditingLocked):
            await svc.edit_circle(s, org, circle, CircleEditRequest(name="Renamed Too Late"))
