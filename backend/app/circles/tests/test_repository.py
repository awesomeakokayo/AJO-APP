"""Integration tests: audit trail, activity feed, schedules + repo helpers."""

import pytest
from sqlalchemy import select

from app.auth.service import register
from app.circles import repository as repo
from app.circles import service as svc
from app.circles.exceptions import ExitAlreadyRequested
from app.circles.models import CircleAudit
from app.circles.schemas import (
    CircleCreateRequest,
    ExitRequestCreate,
    InvitationGenerateRequest,
    JoinDecisionRequest,
    RulesAcceptRequest,
)
from app.db import base as db_base


async def _user(session, name, phone, email):
    return await register(
        full_name=name,
        phone=phone,
        email=email,
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )


async def _circle(session, org, **kw):
    payload = dict(
        name="Audit Circle",
        circle_type="private",
        contribution_amount=5000,
        frequency="monthly",
        min_members=3,
        max_members=3,
        payout_order="entry_order",
    )
    payload.update(kw)
    return await svc.create_circle(session, org, CircleCreateRequest(**payload))


async def _fill_circle(session, org, circle):
    """Open to activation: invite -> redeem -> approve -> rules -> active."""
    for idx, phone_email in enumerate(
        [("+2348100000291", "fill1@example.com"), ("+2348100000292", "fill2@example.com")]
    ):
        inv = await svc.generate_invitation(session, org, circle, InvitationGenerateRequest())
        member = await _user(session, f"FillMem{idx}", *phone_email)
        await svc.redeem_invitation(session, member, inv.code)
        req = await repo.get_open_join_request(session, circle.id, member.id)
        await svc.decide_join_request(session, org, req, JoinDecisionRequest(decision="approve"))
        await svc.accept_rules(session, member, circle, RulesAcceptRequest(accept=True))
    await svc.mark_ready(session, org, circle)
    await svc.activate_circle(session, org, circle)


async def test_audit_rows_written_on_lifecycle_events():
    async with db_base.async_session_factory() as s:
        org = await _user(s, "AuditOrg", "+2348100000201", "auditorg@example.com")
        circle = await _circle(s, org)

        rows = (
            (await s.execute(select(CircleAudit).where(CircleAudit.circle_id == circle.id)))
            .scalars()
            .all()
        )
        actions = {r.action for r in rows}
        assert "circle.created" in actions
        assert all(r.correlation_id for r in rows if r.action == "circle.created")


async def test_activity_feed_records_creation():
    async with db_base.async_session_factory() as s:
        org = await _user(s, "ActOrg", "+2348100000202", "actorg@example.com")
        circle = await _circle(s, org)
        rows = await repo.list_activities(s, circle.id)
        assert len(rows) == 1
        assert rows[0].activity_type == "circle.created"


async def test_schedule_cycle_generation():
    async with db_base.async_session_factory() as s:
        org = await _user(s, "SchOrg", "+2348100000203", "schorg@example.com")
        circle = await _circle(s, org)
        await _fill_circle(s, org, circle)

        rows = await repo.list_schedules(s, circle.id)
        assert len(rows) == 3
        assert rows[0].cycle == 1
        assert rows[0].due_date is not None
        assert rows[0].amount == circle.contribution_amount


async def test_mark_payout_received_updates_membership():
    async with db_base.async_session_factory() as s:
        org = await _user(s, "PayOrg", "+2348100000205", "payorg@example.com")
        circle = await _circle(s, org)
        await _fill_circle(s, org, circle)

        memberships = await repo.get_memberships(s, circle.id)
        member = next(m for m in memberships if m.user_id != org.id)
        await svc.mark_membership_payout_received(s, circle, member, 5000)
        assert member.payout_received_count == 1
        audit = (
            await s.execute(select(CircleAudit).where(CircleAudit.action == "payout.received"))
        ).scalar_one()
        assert audit.entity_id == member.id


async def test_exit_request_dupe_guard_via_audit():
    async with db_base.async_session_factory() as s:
        org = await _user(s, "DupOrg", "+2348100000207", "duporg@example.com")
        circle = await _circle(s, org)
        members = []
        for idx, phone_email in enumerate(
            [("+2348100000201", "dupmem@example.com"), ("+2348100000202", "dupmem2@example.com")]
        ):
            inv = await svc.generate_invitation(s, org, circle, InvitationGenerateRequest())
            member = await _user(s, f"DupMem{idx}", *phone_email)
            await svc.redeem_invitation(s, member, inv.code)
            req = await repo.get_open_join_request(s, circle.id, member.id)
            await svc.decide_join_request(s, org, req, JoinDecisionRequest(decision="approve"))
            await svc.accept_rules(s, member, circle, RulesAcceptRequest(accept=True))
            members.append(member)
        await svc.mark_ready(s, org, circle)
        await svc.activate_circle(s, org, circle)

        await svc.request_exit(s, members[0], circle, ExitRequestCreate(reason="first"))
        with pytest.raises(ExitAlreadyRequested):
            await svc.request_exit(s, members[0], circle, ExitRequestCreate(reason="second"))


async def test_repo_helpers(clean_tables):
    async with db_base.async_session_factory() as s:
        org = await _user(s, "RepoOrg", "+2348100000209", "repoorg@example.com")
        circle = await _circle(s, org)

        assert await repo.is_member(s, circle.id, org.id) is True
        assert await repo.count_occupied_slots(s, circle.id) == 1
        assert await repo.get_circle_by_code(s, "XXXXXX") is None

        memberships = await repo.list_my_memberships(s, org.id)
        assert len(memberships) == 1

        circles = await repo.list_circles_for_user(s, org.id)
        assert len(circles) == 1

        member_id = memberships[0].id
        assert await repo.get_membership_by_id(s, member_id) is not None
        assert await repo.get_settings(s, circle.id) is not None
        assert (await repo.get_latest_rules_version(s, circle.id)) >= 1
