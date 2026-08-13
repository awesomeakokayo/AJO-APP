"""Persistence helpers for the risk domain."""

from datetime import datetime, timezone
from typing import Sequence
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.risk.constants import ASSESSMENT_TTL
from app.risk.models import RiskAssessment, RiskPolicyVersion


async def get_active_policy(session: AsyncSession) -> RiskPolicyVersion | None:
    result = await session.execute(
        select(RiskPolicyVersion)
        .where(RiskPolicyVersion.is_active)
        .order_by(RiskPolicyVersion.version.desc())
    )
    return result.scalars().first()


async def get_latest_assessment(
    session: AsyncSession, user_id: UUID, scope: str
) -> RiskAssessment | None:
    result = await session.execute(
        select(RiskAssessment)
        .where(RiskAssessment.user_id == user_id, RiskAssessment.scope == scope)
        .order_by(RiskAssessment.created_at.desc())
        .limit(1)
    )
    return result.scalars().first()


async def list_user_assessments(
    session: AsyncSession, user_id: UUID, *, only_current: bool = True
) -> Sequence[RiskAssessment]:
    stmt = (
        select(RiskAssessment)
        .where(RiskAssessment.user_id == user_id)
        .order_by(RiskAssessment.created_at.desc())
    )
    if only_current:
        stmt = stmt.distinct(RiskAssessment.scope)
    result = await session.execute(stmt)
    return result.scalars().all()


async def upsert_assessment(
    session: AsyncSession,
    *,
    user_id: UUID,
    scope: str,
    policy_version: str,
    score: float,
    risk_level: str,
    factors: str,
    sample_size: int,
    confidence: float,
    now: datetime | None = None,
) -> RiskAssessment:
    """Persist the latest assessment for (user, scope, policy_version).

    History is preserved within a policy version by replacing the prior
    same-key row (the constraint is unique on user_id+scope+policy_version),
    so the most recent assessment always wins while older policy versions
    remain on disk for audit.
    """
    now = now or datetime.now(timezone.utc)
    await session.execute(
        sa.delete(RiskAssessment).where(
            RiskAssessment.user_id == user_id,
            RiskAssessment.scope == scope,
            RiskAssessment.policy_version == policy_version,
        )
    )
    assessment = RiskAssessment(
        user_id=user_id,
        scope=scope,
        policy_version=policy_version,
        score=score,
        risk_level=risk_level,
        factors=factors,
        sample_size=sample_size,
        confidence=confidence,
        created_at=now,
        expires_at=now + ASSESSMENT_TTL,
    )
    session.add(assessment)
    return assessment


async def set_user_risk_score(session: AsyncSession, user_id: UUID, score: float) -> None:
    from app.auth.models import User

    await session.execute(sa.update(User).where(User.id == user_id).values(risk_score=score))
