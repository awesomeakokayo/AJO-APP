"""Risk assessment service: the single authority that reads signals and
persists RiskAssessment rows + the mirrored user.risk_score.

All signal collection is read-only against trust, circles, contributions, auth
and security tables. The risk domain never writes any of those contexts.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging_ import get_logger
from app.risk import scores
from app.risk.constants import (
    ORGANIZER_TRUST_BLEND,
    RISK_POLICY_VERSION,
    SCOPE_ORGANIZER_QUALITY,
    SCOPE_OVERALL,
    SCOPE_SECURITY,
)
from app.risk.models import RiskAssessment
from app.risk.repository import (
    get_active_policy,
    set_user_risk_score,
    upsert_assessment,
)

logger = get_logger(__name__)


async def _seed_default_policy(session: AsyncSession):
    """Ensure a default active policy exists; used on first assessment."""
    from app.risk.constants import (
        CONFIDENCE_SAMPLE_CAP,
        ORGANIZER_RISK_WEIGHT,
        ORGANIZER_WEIGHTS,
        SECURITY_RISK_WEIGHT,
        SECURITY_WEIGHTS,
        WAIVED_PENALTY_CAP,
    )
    from app.risk.models import RiskPolicyVersion

    existing = await get_active_policy(session)
    if existing is not None:
        return existing
    policy_obj = RiskPolicyVersion(
        id=uuid.uuid4(),
        version=RISK_POLICY_VERSION,
        is_active=True,
        factors=json.dumps(
            {
                "weights": {
                    "organizer": dict(ORGANIZER_WEIGHTS),
                    "security": dict(SECURITY_WEIGHTS),
                    "overall_blend": {
                        "organizer_risk": ORGANIZER_RISK_WEIGHT,
                        "security_risk": SECURITY_RISK_WEIGHT,
                    },
                },
                "caps": {
                    "waived_penalty_cap": WAIVED_PENALTY_CAP,
                    "confidence_sample_cap": CONFIDENCE_SAMPLE_CAP,
                },
            }
        ),
        created_at=datetime.now(timezone.utc),
        created_by=None,
    )
    session.add(policy_obj)
    await session.flush()
    return policy_obj


async def _collect_organizer_signals(
    session: AsyncSession, organizer_id: UUID
) -> scores.OrganizerSignals:
    """Aggregate every organizer-quality signal for a user who organizes circles."""
    from app.circles.constants import CIRCLE_STATUS_CANCELLED, CIRCLE_STATUS_COMPLETED
    from app.circles.models import Circle
    from app.contributions.constants import PAYOUT_FAILED
    from app.contributions.models import (
        ContributionObligation,
        ContributionPenalty,
        PayoutObligation,
    )

    total_required = (
        await session.scalar(
            sa.select(func.count())
            .select_from(ContributionObligation)
            .join(Circle, Circle.id == ContributionObligation.circle_id)
            .where(
                Circle.organizer_id == organizer_id,
                ContributionObligation.status != "cancelled",
            )
        )
        or 0
    )

    paid_required = (
        await session.scalar(
            sa.select(func.count())
            .select_from(ContributionObligation)
            .join(Circle, Circle.id == ContributionObligation.circle_id)
            .where(
                Circle.organizer_id == organizer_id,
                ContributionObligation.status == "paid",
            )
        )
        or 0
    )

    failed_payouts = (
        await session.scalar(
            sa.select(func.count())
            .select_from(PayoutObligation)
            .join(Circle, Circle.id == PayoutObligation.circle_id)
            .where(Circle.organizer_id == organizer_id, PayoutObligation.status == PAYOUT_FAILED)
        )
        or 0
    )

    waived_penalties = (
        await session.scalar(
            sa.select(func.count())
            .select_from(ContributionPenalty)
            .join(Circle, Circle.id == ContributionPenalty.circle_id)
            .where(
                Circle.organizer_id == organizer_id,
                ContributionPenalty.status.in_(["waived", "partially_waived"]),
            )
        )
        or 0
    )

    completed_circles = (
        await session.scalar(
            sa.select(func.count())
            .select_from(Circle)
            .where(Circle.organizer_id == organizer_id, Circle.status == CIRCLE_STATUS_COMPLETED)
        )
        or 0
    )

    cancelled_circles = (
        await session.scalar(
            sa.select(func.count())
            .select_from(Circle)
            .where(Circle.organizer_id == organizer_id, Circle.status == CIRCLE_STATUS_CANCELLED)
        )
        or 0
    )

    # Disputes: no dedicated disputes table exists in the schema; the only
    # possible source is circle_audits with a 'dispute.*' action. Count those
    # if any, else 0.
    dispute_count = (
        await session.scalar(
            sa.select(func.count())
            .select_from(sa.table("circle_audits"))
            .where(sa.text("circle_audits.action = 'dispute.resolved'"))
        )
        or 0
    )

    return scores.OrganizerSignals(
        total_obligations=int(total_required),
        paid_obligations=int(paid_required),
        failed_payout_count=int(failed_payouts),
        waived_penalty_count=int(waived_penalties),
        completed_circle_count=int(completed_circles),
        cancelled_circle_count=int(cancelled_circles),
        dispute_count=int(dispute_count),
    )


async def _collect_security_signals(session: AsyncSession, user_id: UUID) -> scores.SecuritySignals:
    from app.users.models import SecurityEvent

    failed_logins = (
        await session.scalar(
            sa.select(func.count())
            .select_from(SecurityEvent)
            .where(
                SecurityEvent.user_id == user_id,
                SecurityEvent.event_type == "failed_login_threshold",
            )
        )
        or 0
    )

    pin_resets = (
        await session.scalar(
            sa.select(func.count())
            .select_from(SecurityEvent)
            .where(SecurityEvent.user_id == user_id, SecurityEvent.event_type == "pin_reset")
        )
        or 0
    )

    new_devices = (
        await session.scalar(
            sa.select(func.count())
            .select_from(SecurityEvent)
            .where(SecurityEvent.user_id == user_id, SecurityEvent.event_type == "new_device")
        )
        or 0
    )

    suspensions = (
        await session.scalar(
            sa.select(func.count())
            .select_from(SecurityEvent)
            .where(
                SecurityEvent.user_id == user_id, SecurityEvent.event_type == "admin.user_suspended"
            )
        )
        or 0
    )

    return scores.SecuritySignals(
        failed_login_threshold_count=int(failed_logins),
        pin_reset_count=int(pin_resets),
        new_device_count=int(new_devices),
        suspension_count=int(suspensions),
    )


async def _collect_organizer_trust(session: AsyncSession, organizer_id: UUID) -> Decimal:
    """Pull organizer's existing trust index (0-5 scale) -> 0-1 normalized."""
    from app.users.models import TrustProfile

    row = await session.scalar(
        sa.select(TrustProfile.overall_trust_index).where(TrustProfile.user_id == organizer_id)
    )
    if row is None:
        return Decimal("0")
    return Decimal(str(row)) / Decimal("5")


async def _organizer_quality_result(
    session: AsyncSession, organizer_id: UUID
) -> tuple[scores.RiskResult, dict]:
    """Score organizer quality, folding in the organizer's trust index."""
    signals = await _collect_organizer_signals(session, organizer_id)
    trust_norm = await _collect_organizer_trust(session, organizer_id)

    base = scores.compute_organizer_quality(signals)

    # organizer_trust (0-1) replaces the neutrality of the maturity slot's
    # implicit trust component with the real trust index. Blend per
    # ORGANIZER_TRUST_BLEND: most weight on signal-driven quality, a fraction
    # on the organizer's existing trust index.
    blend = Decimal(str(ORGANIZER_TRUST_BLEND))
    quality = scores._clamp01(base.score * (Decimal(1) - blend) + trust_norm * blend)
    confidence = base.confidence
    blended = confidence * quality + (Decimal(1) - confidence) * scores.NEUTRAL

    result = scores.RiskResult(
        score=blended,
        confidence=confidence,
        components=base.components,
        sample_size=base.sample_size,
    )
    raw = {
        "signals": {
            "total_obligations": signals.total_obligations,
            "paid_obligations": signals.paid_obligations,
            "failed_payout_count": signals.failed_payout_count,
            "waived_penalty_count": signals.waived_penalty_count,
            "completed_circle_count": signals.completed_circle_count,
            "cancelled_circle_count": signals.cancelled_circle_count,
            "dispute_count": signals.dispute_count,
            "organizer_trust_normalized": float(trust_norm),
        },
        "components": [
            {"name": c.name, "value": float(c.value), "weight": float(c.weight)}
            for c in base.components
        ],
    }
    return result, raw


async def _security_risk_result(
    session: AsyncSession, user_id: UUID
) -> tuple[scores.RiskResult, dict]:
    signals = await _collect_security_signals(session, user_id)
    base = scores.compute_security_risk(signals)
    raw = {
        "signals": {
            "failed_login_threshold_count": signals.failed_login_threshold_count,
            "pin_reset_count": signals.pin_reset_count,
            "new_device_count": signals.new_device_count,
            "suspension_count": signals.suspension_count,
        },
        "components": [
            {"name": c.name, "value": float(c.value), "weight": float(c.weight)}
            for c in base.components
        ],
    }
    return base, raw


def _level_from_risk(score: Decimal) -> str:
    return scores.level_for_score(scores._clamp01(score))


async def assess_user_risk(user_id: UUID, session: AsyncSession) -> RiskAssessment | None:
    """Compute overall risk for a single user and persist assessment rows.

    Organizer-quality is only meaningful for users who have organized circles;
    for everyone else the organizer component regresses to the neutral baseline
    and only security history shifts the score.
    """
    user_id = UUID(str(user_id))
    previous_overall = await _read_overall_score(session, user_id)
    policy = await get_active_policy(session)
    if policy is None:
        policy = await _seed_default_policy(session)
    version = policy.version

    organizer_result, organizer_raw = await _organizer_quality_result(session, user_id)
    security_result, security_raw = await _security_risk_result(session, user_id)
    overall = scores.compute_overall_risk(organizer_result, security_result)

    now = datetime.now(timezone.utc)

    org_risk = Decimal(1) - organizer_result.score
    await upsert_assessment(
        session,
        user_id=user_id,
        scope=SCOPE_ORGANIZER_QUALITY,
        policy_version=version,
        score=float(scores._clamp01(org_risk)),
        risk_level=_level_from_risk(org_risk),
        factors=json.dumps(organizer_raw),
        sample_size=organizer_result.sample_size,
        confidence=float(organizer_result.confidence),
        now=now,
    )

    await upsert_assessment(
        session,
        user_id=user_id,
        scope=SCOPE_SECURITY,
        policy_version=version,
        score=float(security_result.score),
        risk_level=_level_from_risk(security_result.score),
        factors=json.dumps(security_raw),
        sample_size=security_result.sample_size,
        confidence=float(security_result.confidence),
        now=now,
    )

    overall_row = await upsert_assessment(
        session,
        user_id=user_id,
        scope=SCOPE_OVERALL,
        policy_version=version,
        score=float(overall.score),
        risk_level=_level_from_risk(overall.score),
        factors=json.dumps(
            {
                "organizer_quality": {
                    "risk": float(scores._clamp01(org_risk)),
                    "confidence": float(organizer_result.confidence),
                },
                "security": {
                    "risk": float(security_result.score),
                    "confidence": float(security_result.confidence),
                },
                "components": [
                    {"name": c.name, "value": float(c.value), "weight": float(c.weight)}
                    for c in overall.components
                ],
            }
        ),
        sample_size=overall.sample_size,
        confidence=float(overall.confidence),
        now=now,
    )

    await set_user_risk_score(session, user_id, float(overall.score))

    # Notify consumers (recommendations invalidation) only when the overall
    # assessment actually moved, so the nightly batch does not flood the
    # bus with no-op events (M4: subscribed but never produced).
    new_overall = Decimal(str(overall.score))
    if previous_overall != new_overall:
        from app.shared.events import DomainEvent
        from app.trust.outbox import enqueue

        await enqueue(
            session,
            DomainEvent.build(
                type="risk.assessment_updated",
                actor="risk",
                source="risk_engine",
                reason="risk assessment updated",
                payload={"risk_level": str(_level_from_risk(new_overall))},
                user_id=str(user_id),
                version=1,
            ),
        )

    await session.flush()
    return overall_row


async def refresh_user_risk(user_id: UUID, session: AsyncSession) -> Decimal:
    """Re-assess a single user end-to-end. Returns the overall risk score."""
    await assess_user_risk(user_id, session)
    await session.commit()
    score = await _read_overall_score(session, user_id)
    return score


async def recompute_for_circle(session: AsyncSession, circle_id: UUID) -> Decimal | None:
    """Recompute risk for the organizer of the given circle.

    Used by subscribers that only have a circle_id in the event payload.
    """
    from app.circles.models import Circle

    organizer_id = await session.scalar(
        sa.select(Circle.organizer_id).where(Circle.id == circle_id)
    )
    if organizer_id is None:
        return None
    return await refresh_user_risk(organizer_id, session)


async def _read_overall_score(session: AsyncSession, user_id: UUID) -> Decimal:
    result = await session.execute(
        select(RiskAssessment.score).where(
            RiskAssessment.user_id == user_id,
            RiskAssessment.scope == SCOPE_OVERALL,
        )
    )
    value = result.scalars().first()
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


async def refresh_all_risk() -> int:
    """Nightly pass: re-assess every organizer and every user with a trust profile.

    Each user is assessed in its own short transaction so a single bad row
    cannot abort the whole batch.
    """
    from app.circles.models import Circle
    from app.db.base import async_session_factory
    from app.users.models import TrustProfile

    async with async_session_factory() as session:
        org_rows = await session.execute(sa.select(sa.func.distinct(Circle.organizer_id)))
        trust_rows = await session.execute(sa.select(sa.func.distinct(TrustProfile.user_id)))

    user_ids = {row[0] for row in org_rows} | {row[0] for row in trust_rows}
    count = 0
    for uid in user_ids:
        try:
            async with async_session_factory() as session:
                await assess_user_risk(uid, session)
                await session.commit()
                count += 1
        except Exception:
            logger.exception("Risk refresh skipped user %s", uid)
    return count
