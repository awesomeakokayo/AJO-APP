"""Trust recalculation service: the single authority that persists scores.

All recalculation paths (event subscriber, Celery tasks, nightly batch,
admin overrides) funnel through `recalculate_trust`. Recalculation is
idempotent: it recomputes from the whole TrustEvent ledger, so running it
twice converges on the same snapshot. When a triggering event is provided
(via correlation_id), its TrustEvent row is backfilled with the previous and
new overall scores for the enriched audit trail.
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import AuditLog
from app.core.logging_ import get_logger
from app.trust.engine import EventLedgerItem, compute_snapshot
from app.users.models import TrustEvent, TrustProfile

logger = get_logger(__name__)


def _coerce_uuid(value) -> UUID:
    if isinstance(value, UUID):
        return value
    return UUID(str(value))


async def _load_profile(user_id: UUID, session: AsyncSession) -> TrustProfile:
    result = await session.execute(select(TrustProfile).where(TrustProfile.user_id == user_id))
    profile = result.scalar_one_or_none()
    if profile is None:
        profile = TrustProfile(user_id=user_id)
        session.add(profile)
        await session.flush()
    return profile


async def _load_ledger(user_id: UUID, session: AsyncSession) -> list[EventLedgerItem]:
    result = await session.execute(
        select(TrustEvent).where(TrustEvent.user_id == user_id).order_by(TrustEvent.created_at)
    )
    return [EventLedgerItem(ev.event_type, Decimal(str(ev.weight))) for ev in result.scalars()]


async def recalculate_trust(
    user_id: UUID,
    session: AsyncSession,
    trigger_event_id: str | None = None,
) -> int:
    """Recompute and persist a user's trust snapshot.

    Returns the resulting trust level. `trigger_event_id` points at the
    TrustEvent row that caused this recalculation; its previous_score and
    new_score columns are backfilled with the overall index before/after.
    """
    user_id = _coerce_uuid(user_id)
    profile = await _load_profile(user_id, session)
    previous = Decimal(str(profile.overall_trust_index))

    ledger = await _load_ledger(user_id, session)
    snapshot = compute_snapshot(ledger)

    profile.identity_confidence = snapshot.identity_confidence
    profile.contribution_reliability = snapshot.contribution_reliability
    profile.community_rating = snapshot.community_rating
    profile.organizer_rating = snapshot.organizer_rating
    profile.financial_stability = snapshot.financial_stability
    profile.overall_trust_index = snapshot.overall_trust_index
    profile.trust_level = snapshot.trust_level
    from datetime import datetime, timezone

    profile.last_recalculated_at = datetime.now(timezone.utc)

    if trigger_event_id:
        try:
            trigger_uuid = UUID(str(trigger_event_id))
        except ValueError:
            trigger_uuid = None
        if trigger_uuid is not None:
            await session.execute(
                update(TrustEvent)
                .where(TrustEvent.id == trigger_uuid)
                .values(
                    previous_score=float(previous),
                    new_score=snapshot.overall_trust_index,
                )
            )

    old_level = _level_from_overall(float(previous))
    if old_level != snapshot.trust_level:
        session.add(
            AuditLog(
                user_id=user_id,
                action="user.trust_level_changed",
                metadata_=(
                    f'{{"old_level": {old_level}, "new_level": {snapshot.trust_level},'
                    f' "old_score": {float(previous):.4f}, "new_score": {snapshot.overall_trust_index:.4f}}}'
                ),
            )
        )
        logger.info(
            "Trust level for user %s changed %d -> %d (score %.4f -> %.4f)",
            user_id,
            old_level,
            snapshot.trust_level,
            float(previous),
            snapshot.overall_trust_index,
        )

    # Notify consumers (recommendations invalidation) that the trust profile
    # moved. Emitted through the outbox in the SAME transaction as the
    # snapshot write, so the event can never be lost (M4: these events were
    # subscribed to but never produced).
    from app.shared.events import DomainEvent
    from app.trust.outbox import enqueue

    await enqueue(
        session,
        DomainEvent.build(
            type="trust.score_changed",
            actor="trust",
            source="trust_engine",
            reason="trust snapshot recalculated",
            user_id=str(user_id),
            version=1,
        ),
    )
    if old_level != snapshot.trust_level:
        await enqueue(
            session,
            DomainEvent.build(
                type="trust.level_changed",
                actor="trust",
                source="trust_engine",
                reason=f"trust level changed {old_level} -> {snapshot.trust_level}",
                user_id=str(user_id),
                version=1,
            ),
        )

    await session.flush()
    return snapshot.trust_level


def _level_from_overall(overall: float) -> int:
    from app.trust.weights import LEVEL_THRESHOLDS

    for threshold, level in reversed(LEVEL_THRESHOLDS):
        if overall >= float(threshold):
            return level
    return 0


async def apply_admin_override(
    user_id: UUID,
    target_level: int,
    reason: str,
    admin_id: UUID,
    session: AsyncSession,
) -> int:
    """Set a user's trust level directly by writing a compensating TrustEvent
    equal to the exact overall-score difference between current and target."""
    from app.core.exceptions import BadRequestException, NotFoundException

    user_id = _coerce_uuid(user_id)
    if target_level < 0 or target_level > 5:
        raise BadRequestException("Trust level must be between 0 and 5")

    profile = await _load_profile(user_id, session)
    if profile is None:
        raise NotFoundException("User trust profile not found")

    current_overall = Decimal(str(profile.overall_trust_index))
    target_overall = Decimal(str(_level_floor_overall(target_level)))
    delta = target_overall - current_overall
    if delta == 0:
        return profile.trust_level

    direction = "increase" if delta > 0 else "decrease"
    event = TrustEvent(
        user_id=user_id,
        event_type="admin.trust_override",
        direction=direction,
        weight=float(delta),
        reason=reason,
    )
    session.add(event)
    await session.flush()

    return await recalculate_trust(user_id, session, trigger_event_id=str(event.id))


def _level_floor_overall(level: int) -> float:
    """The overall index a user must reach to obtain `level`."""
    from app.trust.weights import LEVEL_THRESHOLDS

    threshold = 0.0
    for t, lvl in LEVEL_THRESHOLDS:
        if lvl <= level:
            threshold = max(threshold, float(t))
    return threshold
