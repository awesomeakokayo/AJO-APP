"""DB-backed tests for the risk service."""

from datetime import datetime, timezone

import pytest
import sqlalchemy as sa

from app.circles.constants import (
    CIRCLE_STATUS_COMPLETED,
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_ROLE_MEMBER,
)
from app.circles.models import CircleMembership
from app.contributions.constants import OBLIGATION_MISSED, OBLIGATION_PAID
from app.contributions.models import ContributionCycle, ContributionObligation, ContributionPlan
from app.risk.constants import (
    RISK_POLICY_VERSION,
    SCOPE_ORGANIZER_QUALITY,
    SCOPE_OVERALL,
    SCOPE_SECURITY,
)
from app.risk.models import RiskAssessment
from app.risk.repository import get_active_policy
from app.risk.service import assess_user_risk, refresh_all_risk, refresh_user_risk

from .conftest import make_circle, make_trust_profile, make_user


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _add_member(session, circle, user, role=MEMBERSHIP_ROLE_MEMBER):
    mem = CircleMembership(
        circle_id=circle.id,
        user_id=user.id,
        role=role,
        status=MEMBERSHIP_ACTIVE,
        joined_at=_now(),
    )
    session.add(mem)
    await session.flush()
    return mem


async def _add_plan_cycle(session, circle, cycle_count=1, status="active"):
    plan = ContributionPlan(
        circle_id=circle.id,
        rules_version=1,
        amount_minor=2000000,
        currency="NGN",
        frequency="weekly",
        grace_hours=24,
        cycle_count=cycle_count,
        starts_at=_now(),
    )
    session.add(plan)
    await session.flush()
    cycle = ContributionCycle(
        circle_id=circle.id,
        plan_id=plan.id,
        number=1,
        starts_at=_now(),
        ends_at=_now(),
        status=status,
    )
    session.add(cycle)
    await session.flush()
    return plan, cycle


async def test_new_user_assessment_is_neutral(db):
    user = await make_user(db, "Neutral")
    await db.commit()

    row = await assess_user_risk(user.id, db)
    await db.refresh(user)

    assert row is not None
    assert row.scope == SCOPE_OVERALL
    assert 0.0 <= row.score <= 1.0
    assert row.risk_level == "medium"  # 0.5 -> medium band
    assert float(user.risk_score) == pytest.approx(row.score)


async def test_organizer_with_all_paid_obligations_scores_low_risk(db):
    organizer = await make_user(db, "GoodOrganizer")
    m1 = await make_user(db, "M1")
    m2 = await make_user(db, "M2")
    await db.commit()

    circle = await make_circle(db, organizer, status=CIRCLE_STATUS_COMPLETED)
    om = await _add_member(db, circle, organizer, role=MEMBERSHIP_ROLE_MEMBER)
    mem1 = await _add_member(db, circle, m1)
    mem2 = await _add_member(db, circle, m2)
    _, cycle = await _add_plan_cycle(db, circle, cycle_count=1, status="completed")

    for membership in (om, mem1, mem2):
        db.add(
            ContributionObligation(
                circle_id=circle.id,
                cycle_id=cycle.id,
                membership_id=membership.id,
                amount_minor=2000000,
                currency="NGN",
                due_at=_now(),
                grace_until=_now(),
                status=OBLIGATION_PAID,
            )
        )
    await db.flush()

    # Give the organizer a strong trust index so the organizer-trust signal
    # reflects a credible reputation (as it would in production).
    await make_trust_profile(db, organizer.id, overall_trust_index=5.0)
    await db.commit()

    overall = await assess_user_risk(organizer.id, db)
    assert overall.scope == SCOPE_OVERALL
    assert float(overall.score) < 0.5
    assert overall.risk_level in ("low", "medium")


async def test_poor_organizer_is_higher_risk(db):
    organizer = await make_user(db, "BadOrganizer")
    await db.commit()

    circle = await make_circle(db, organizer, status="active")
    _, cycle = await _add_plan_cycle(db, circle, cycle_count=2, status="active")

    obligations = []
    for i in range(9):
        member = await make_user(db, f"BadMember{i}")
        mem = await _add_member(db, circle, member)
        obligations.append(
            ContributionObligation(
                circle_id=circle.id,
                cycle_id=cycle.id,
                membership_id=mem.id,
                amount_minor=2000000,
                currency="NGN",
                due_at=_now(),
                grace_until=_now(),
                status=OBLIGATION_MISSED,
            )
        )
    db.add_all(obligations)
    await db.flush()

    overall = await assess_user_risk(organizer.id, db)
    assert float(overall.score) >= 0.5
    assert overall.risk_level in ("high", "medium")


async def test_assessment_persists_three_scopes_and_active_policy(db):
    user = await make_user(db, "Scoped")
    await db.commit()
    await assess_user_risk(user.id, db)

    scopes = [
        r
        for r in (
            await db.execute(
                sa.select(RiskAssessment.scope).where(RiskAssessment.user_id == user.id)
            )
        ).scalars()
    ]
    assert SCOPE_ORGANIZER_QUALITY in scopes
    assert SCOPE_SECURITY in scopes
    assert SCOPE_OVERALL in scopes

    policy = await get_active_policy(db)
    assert policy is not None
    assert policy.version == RISK_POLICY_VERSION


async def test_refresh_all_risk_does_not_crash_on_empty(db):
    count = await refresh_all_risk()
    assert count == 0


async def test_refresh_user_risk_commits_and_updates_score(db):
    user = await make_user(db, "Refresh")
    await db.commit()
    score = await refresh_user_risk(user.id, db)
    await db.refresh(user)
    assert 0.0 <= float(score) <= 1.0
    assert float(user.risk_score) == pytest.approx(float(score))
